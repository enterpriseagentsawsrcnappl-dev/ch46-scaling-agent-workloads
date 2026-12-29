"""HTTP API for the scaling project. Swagger UI at /docs, OpenAPI at /openapi.json.

Callers identify themselves with the X-Principal header set by the gateway; roles decide access.
PRD: PRD-CH46-SCALING-AGENT-WORKLOADS.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools as scale_tools
from app.agent import SupportAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store
from app.tools import AccessDenied, Admission, ScalePolicy

_state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    _state["store"] = store
    _state["settings"] = settings
    _state["policy"] = ScalePolicy.from_settings(settings)
    _state["agent"] = SupportAgent(store, build_model(settings), Admission(settings.model_quota), settings)
    mcp_server.bind_store(store)
    yield


app = FastAPI(
    title="Scaling a Support Agent to Peak Load (ch46)",
    version="0.1.0",
    description="Scales a retail support agent to a 10x peak with queue-based autoscaling, concurrency quota "
                "and load shedding with a clear message. PRD: PRD-CH46-SCALING-AGENT-WORKLOADS.",
    lifespan=lifespan,
)


class ErrorOut(BaseModel):
    code: str
    message: str


class RequestIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000, examples=["Where is my order?"])


class RequestOut(BaseModel):
    status: str = Field(description="answered, shed, denied or failed")
    answer: str
    retry_after_s: int | None = None
    trace: list[str]


class PolicyOut(BaseModel):
    min_instances: int
    max_instances: int
    step: int
    model_quota: int
    max_wait_s: float
    tick_s: int


class EvaluateIn(BaseModel):
    current_instances: int = Field(ge=1, le=1000)
    queue_depth: int = Field(ge=0)
    shed: int = Field(ge=0)


class DecisionOut(BaseModel):
    current_instances: int
    desired_instances: int
    queue_bound: int
    reason: str


class SimulateIn(BaseModel):
    baseline_rps: float = Field(default=1.0, gt=0, le=100)
    multiplier: int = Field(default=10, ge=1, le=50)


class SimulateOut(BaseModel):
    accepted: int
    shed: int
    p95_ms: int
    peak_instances: int
    scale_up_seconds: int
    scale_down_seconds: int | None
    back_to_baseline: bool


class MinuteOut(BaseModel):
    minute: int
    accepted: int
    shed: int
    throttled: int
    p95_ms: int


def _principal(x_principal: str | None) -> str | None:
    return x_principal


def _authorize(roles: set[str], x_principal: str | None) -> None:
    try:
        scale_tools.authorize(_state["store"], x_principal, roles)
    except AccessDenied as exc:
        status = 401 if exc.code == "unauthenticated" else 403
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=detail)


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, str]:
    settings: Settings = _state["settings"]
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.post("/v1/requests", response_model=RequestOut, tags=["support"],
          summary="Send a support question through the agent (sheds with a message when the quota is full)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 502: {"model": RequestOut},
                     503: {"model": RequestOut, "description": "Shed: Retry-After header is set"}})
def submit_request(body: RequestIn, x_principal: str | None = Header(default=None)) -> Any:
    reply = _state["agent"].handle(_principal(x_principal), body.question)
    out = RequestOut(status=reply.status, answer=reply.answer, retry_after_s=reply.retry_after_s, trace=reply.trace)
    if reply.status == "denied":
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": reply.answer})
    if reply.status == "shed":
        return JSONResponse(status_code=503, content=out.model_dump(), headers={"Retry-After": str(reply.retry_after_s)})
    if reply.status == "failed":
        return JSONResponse(status_code=502, content=out.model_dump())
    return out


@app.get("/v1/policy", response_model=PolicyOut, tags=["scaling"], summary="Current scaling and quota settings",
         responses={401: {"model": ErrorOut}})
def policy(x_principal: str | None = Header(default=None)) -> PolicyOut:
    _authorize({"sre", "support_manager", "finance", "service"}, x_principal)
    return PolicyOut(**vars(_state["policy"]))


@app.post("/v1/scaling/evaluate", response_model=DecisionOut, tags=["scaling"],
          summary="Desired instance count for a queue depth and shed count (SRE only)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def evaluate(body: EvaluateIn, x_principal: str | None = Header(default=None)) -> DecisionOut:
    _authorize({"sre"}, x_principal)
    return DecisionOut(**scale_tools.scaling_decision(body.current_instances, body.queue_depth, body.shed, _state["policy"]))


@app.post("/v1/load-tests/simulate", response_model=SimulateOut, tags=["load"],
          summary="Replay a synthetic peak (default 10x) through admission and autoscaling (SRE only)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def simulate(body: SimulateIn, x_principal: str | None = Header(default=None)) -> SimulateOut:
    _authorize({"sre"}, x_principal)
    policy_: ScalePolicy = _state["policy"]
    timeline = scale_tools.simulate(policy_, scale_tools.standard_peak_profile(body.baseline_rps, body.multiplier))
    scale_tools.record_timeline(_state["store"], timeline, policy_.tick_s)
    return SimulateOut(**scale_tools.summarize(timeline, policy_))


@app.get("/v1/capacity/minutes", response_model=list[MinuteOut], tags=["capacity"],
         summary="Accepted, shed and throttled requests per minute",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def minutes(x_principal: str | None = Header(default=None)) -> list[MinuteOut]:
    _authorize(scale_tools.ROLES_CAN_READ_CAPACITY, x_principal)
    return [MinuteOut(**{k: m[k] for k in MinuteOut.model_fields}) for m in scale_tools.capacity_report(_state["store"])]
