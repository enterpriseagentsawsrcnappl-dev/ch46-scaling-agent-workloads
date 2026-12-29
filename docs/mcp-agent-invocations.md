# MCP and Agent Invocations

This sequence shows how an MCP host calls the three tools in `app/mcp_server.py`. Each tool passes its `principal_id` to `authorize` in `app/tools.py` with the role set it needs, so `capacity.status` is open to SRE, support manager and finance, while `scaling.evaluate` and `load.simulate` are limited to SRE. The support agent is not exposed as an MCP tool, so the admission quota applies only to the HTTP request path.

```mermaid
sequenceDiagram
    participant Host as "MCP host"
    participant Srv as "app/mcp_server.py FastMCP"
    participant Tools as "app/tools.py"
    participant Store as "Store"
    Host->>Srv: capacity.status (principal_id)
    Srv->>Tools: authorize(principal, sre, support_manager, finance)
    alt role not allowed
        Tools-->>Srv: AccessDenied
        Srv-->>Host: tool error
    else allowed
        Tools->>Store: capacity minute records
        Srv-->>Host: per-minute capacity
    end
    Host->>Srv: scaling.evaluate (principal_id, instances, queue, shed)
    Srv->>Tools: authorize(principal, sre), scaling_decision
    Srv-->>Host: desired instances and reason, nothing recorded
    Host->>Srv: load.simulate (principal_id, baseline_rps, multiplier)
    Srv->>Tools: authorize(principal, sre), simulate, record_timeline
    Tools->>Store: per-minute capacity records
    Srv-->>Host: summary
```
