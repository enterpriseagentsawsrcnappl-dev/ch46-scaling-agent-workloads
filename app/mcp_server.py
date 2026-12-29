"""MCP server exposing the scaling tools (Model Context Protocol, official Python SDK / FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
The caller is identified by `principal_id`, which the MCP host must set from its verified session.
Each tool checks the same role rules as the REST API.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools as scale_tools
from app.config import get_settings
from app.store import Store, build_store

mcp = FastMCP("agent-scaling")
_store: Store | None = None


def bind_store(store: Store) -> None:
    global _store
    _store = store


def _s() -> Store:
    global _store
    if _store is None:
        bind_store(build_store(get_settings().database_url))
    assert _store is not None
    return _store


@mcp.tool(name="capacity.status")
def capacity_status(principal_id: str) -> list[dict[str, Any]]:
    """Accepted, shed and throttled requests per minute. Needs an SRE, support manager or finance role."""
    scale_tools.authorize(_s(), principal_id, scale_tools.ROLES_CAN_READ_CAPACITY)
    return scale_tools.capacity_report(_s())


@mcp.tool(name="scaling.evaluate")
def scaling_evaluate(principal_id: str, current_instances: int, queue_depth: int, shed: int) -> dict[str, Any]:
    """Desired instance count for the given queue depth and shed count. SRE role only; records nothing."""
    scale_tools.authorize(_s(), principal_id, scale_tools.ROLES_CAN_SCALE)
    return scale_tools.scaling_decision(current_instances, queue_depth, shed, scale_tools.ScalePolicy.from_settings(get_settings()))


@mcp.tool(name="load.simulate")
def load_simulate(principal_id: str, baseline_rps: float = 1.0, multiplier: int = 10) -> dict[str, Any]:
    """Replay a synthetic 10x peak through admission and scaling. SRE role only."""
    scale_tools.authorize(_s(), principal_id, scale_tools.ROLES_CAN_SCALE)
    policy = scale_tools.ScalePolicy.from_settings(get_settings())
    timeline = scale_tools.simulate(policy, scale_tools.standard_peak_profile(baseline_rps, multiplier))
    return scale_tools.summarize(timeline, policy)


if __name__ == "__main__":
    mcp.run()
