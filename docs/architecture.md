# Architecture: Scaling a Support Agent to Peak Load

This diagram shows the FastAPI routes in `app/main.py` and the MCP server in `app/mcp_server.py`, which share the role checks, admission counter, scaling policy and load simulator in `app/tools.py`. The support agent in `app/agent.py` takes an admission slot before it calls the model, and `app/llm.py` selects the offline model or the Bedrock adapter from the settings. The Bedrock path is a stand-in that no test runs; the load numbers come from the deterministic simulator, not from AWS.

```mermaid
flowchart LR
    Client["HTTP client (X-Principal header)"] --> API["app/main.py FastAPI routes"]
    MCPHost["MCP host (stdio)"] --> MCP["app/mcp_server.py FastMCP tools"]
    API --> Agent["app/agent.py SupportAgent"]
    API --> Tools["app/tools.py authorize, scaling_decision, simulate"]
    MCP --> Tools
    Agent --> Admission["app/tools.py Admission (account quota)"]
    Agent --> Articles["app/tools.py search_articles"]
    Agent --> Model["app/llm.py ChatModel"]
    Model --> Offline["OfflineModel"]
    Model -. "stand-in, not run in tests" .-> Bedrock["BedrockModel (Amazon Bedrock)"]
    Tools --> Store["app/store.py Store (PostgreSQL or memory)"]
    Articles --> Store
    Tools --> Store
```
