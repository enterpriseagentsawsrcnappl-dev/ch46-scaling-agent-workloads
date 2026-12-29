import asyncio

from app import mcp_server
from app.seed import seed
from app.store import MemoryStore


def _bind():
    store = MemoryStore()
    seed(store)
    mcp_server.bind_store(store)


def test_mcp_server_exposes_the_three_scaling_tools():
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"capacity.status", "scaling.evaluate", "load.simulate"}


def test_mcp_load_simulate_returns_summary_for_sre():
    _bind()
    result = asyncio.run(mcp_server.mcp.call_tool("load.simulate", {"principal_id": "sre-01"}))
    assert "p95_ms" in str(result)


def test_mcp_scaling_evaluate_denies_finance():
    _bind()
    try:
        asyncio.run(mcp_server.mcp.call_tool("scaling.evaluate", {"principal_id": "finance-01", "current_instances": 2,
                                                                  "queue_depth": 0, "shed": 0}))
    except Exception as exc:
        assert "may not perform" in str(exc)
    else:
        raise AssertionError("finance must not evaluate scaling")
