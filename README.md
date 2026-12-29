# ch46: Scaling a Support Agent to Peak Load

A retail support agent that scales from a normal day to a 10x seasonal peak. Scaling is driven by queue
depth and shed load, concurrent model calls are capped by an account quota, and requests that cannot be
served are shed with a clear message (HTTP 503 and `Retry-After`) rather than failing silently.

## Architecture

- `app/tools.py`: admission (bounded counter for concurrent model calls), the autoscaler decision
  (`next_instances`, a pure function), a deterministic load simulator (`simulate`), role checks
  (`authorize`, deny by default), per-minute capacity records and card-number masking.
- `app/agent.py`: the support agent, a plain function-calling loop. No workflow gate, so no LangGraph.
  Each request takes an admission slot, retrieves help articles, answers, and releases the slot.
  Quota-full requests are shed with a message; model exceptions are reported as `failed`.
- `app/mcp_server.py`: MCP server (FastMCP) over the same tools.
- `app/main.py`: FastAPI app. Callers identify themselves with the `X-Principal` header (set by the gateway).
- Roles: `sre` (scaling, load tests), `support_manager` and `finance` (read capacity), `service` (submit requests).
- Store: records in PostgreSQL (`pgvector/pgvector:pg16`) via JSONB, or in memory for tests.

```
client -> FastAPI (X-Principal) -> SupportAgent -> Admission (quota) -> articles -> model
                                 \-> tools.simulate / scaling_decision -> capacity records (Postgres)
```

## Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health/live` | none | Liveness |
| GET | `/health/ready` | none | Readiness, model and store in use |
| POST | `/v1/requests` | service, support_manager, sre | Ask the support agent; 503 with `Retry-After` when shed |
| GET | `/v1/policy` | any known role | Scaling and quota settings |
| POST | `/v1/scaling/evaluate` | sre | Desired instance count for a queue depth and shed count |
| POST | `/v1/load-tests/simulate` | sre | Replay a synthetic 10x peak and store per-minute capacity |
| GET | `/v1/capacity/minutes` | sre, support_manager, finance | Accepted, shed and throttled requests per minute |

Swagger UI: `/docs`. OpenAPI: `/openapi.json`. Errors use `{"code", "message"}`.

## MCP tools

- `capacity.status(principal_id)`: per-minute capacity records (SRE, support manager, finance).
- `scaling.evaluate(principal_id, current_instances, queue_depth, shed)`: SRE only, records nothing.
- `load.simulate(principal_id, baseline_rps, multiplier)`: SRE only, returns the summary.

## Architecture and flow diagrams

Short forms are below. Full versions are in `docs/`.

```mermaid
flowchart LR
    Client["HTTP client"] --> API["app/main.py routes"]
    Host["MCP host"] --> MCP["app/mcp_server.py tools"]
    API --> Agent["app/agent.py SupportAgent"]
    Agent --> Adm["app/tools.py Admission quota"]
    Agent --> Model["app/llm.py ChatModel"]
    API --> Tools["app/tools.py scaling and simulator"]
    MCP --> Tools
    Tools --> Store["app/store.py Store"]
```

```mermaid
sequenceDiagram
    participant C as Client
    participant API as app/main.py
    participant A as SupportAgent
    C->>API: POST /v1/requests (X-Principal)
    API->>A: handle(principal, question)
    A-->>API: answered, shed (503 Retry-After) or failed (502)
    API-->>C: response
```

```mermaid
stateDiagram-v2
    [*] --> CheckCaller
    CheckCaller --> AcquireSlot: role may submit
    CheckCaller --> Denied: not allowed
    AcquireSlot --> Retrieve: slot taken
    AcquireSlot --> Shed: quota full
    Retrieve --> Answered
    Retrieve --> Failed: model error
    Answered --> [*]
    Failed --> [*]
    Shed --> [*]
    Denied --> [*]
```

```mermaid
sequenceDiagram
    participant Host as MCP host
    participant Srv as app/mcp_server.py
    participant T as app/tools.py
    Host->>Srv: scaling.evaluate or load.simulate (principal_id)
    Srv->>T: authorize(principal, sre)
    T-->>Srv: allowed or AccessDenied
    Srv-->>Host: decision or tool error
```

- [Architecture](docs/architecture.md)
- [Request flow](docs/request-flow.md)
- [Agentic flow](docs/agentic-flow.md)
- [MCP and agent invocations](docs/mcp-agent-invocations.md)

## Run with Docker Compose

```
docker compose up --build
curl http://localhost:19046/health/live
open http://localhost:19046/docs
```

Ports: API `19046`, Postgres `25046`. The demo database password is local-only.

## Tests

```
python -m pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **34 passed**, line coverage **92%** of `app/` (the Bedrock and PostgresStore branches are
included in this figure; both are exercised only by the compose check).

Acceptance criteria covered offline (test names in `tests/unit/test_acceptance.py`):
- `test_load_test_at_10x_baseline_keeps_p95_under_4_seconds`: simulated p95 3.5 s (limit 4 s).
- `test_no_request_fails_silently_and_shed_requests_get_a_message`
- `test_scale_up_to_peak_completes_under_3_minutes`: 30 s from peak onset (simulated).
- `test_scale_down_returns_to_baseline_cost_within_30_minutes`: 5 min (simulated).
- `test_concurrent_model_calls_never_exceed_the_account_quota`: 40 threads, quota 3.
- `test_queue_bound_guarantees_the_latency_budget`

Safety rules tested: deny by default for unknown principals (`test_unknown_principal_is_denied_without_answering`),
role limits on scaling (`test_support_manager_cannot_change_scaling`, `test_mcp_scaling_evaluate_denies_finance`),
masking of card numbers in replies (`test_replies_mask_card_numbers`), failures reported as failures
(`test_model_failure_is_reported_as_failed_and_releases_quota`).

Load numbers come from a deterministic fluid model in `app/tools.py` (1 request/s per instance, 1 s service
time, 30 s ticks). They show the policy logic. They are not measurements of AWS infrastructure. In the
simulated peak, 75 of 9,090 arrivals (0.8%) are shed during the ramp, and each gets the retry message.

## Not exercised

- AWS services are not called by any test. Amazon Bedrock is reached only through `BedrockModel` when
  `SCALE_MODEL_PROVIDER=bedrock`, and that branch is not run.
- Amazon ECS / AWS Lambda / AWS Fargate, Application Auto Scaling, Amazon SQS, Amazon CloudWatch and
  infrastructure as code are not implemented in this project.
- Criteria that need live AWS or real load: the 10x load test against real instances, scale-up and
  scale-down timing on real compute, and the CloudWatch-based scaling signals. The acceptance tests here
  check the policy against the simulator only. Production readiness is not claimed.

## Docker check (recorded)

`docker compose up -d --build`, then: `GET /health/live` returned `{"status":"ok"}` (HTTP 200); `POST /v1/requests`
as `svc-support-agent` returned `answered` (HTTP 200); `POST /v1/load-tests/simulate` as `sre-01` returned HTTP 200
with `p95_ms` 3500, `shed` 75, `scale_up_seconds` 30, `back_to_baseline` true; `/docs` returned HTTP 200.
Then `docker compose down`.
