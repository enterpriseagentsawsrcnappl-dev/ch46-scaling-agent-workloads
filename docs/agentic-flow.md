# Agentic Flow: Support Agent Request States

This state diagram shows the states of one request inside `SupportAgent.handle` in `app/agent.py`. The agent is a plain function-calling loop with no LangGraph and no workflow gate. A request is denied before it takes a slot, shed when the account quota is full, and otherwise answered or failed, and the admission slot is released on every path that took one.

```mermaid
stateDiagram-v2
    [*] --> CheckCaller
    CheckCaller --> Denied: unknown principal or role not allowed
    CheckCaller --> AcquireSlot: role may submit
    AcquireSlot --> Shed: quota full
    AcquireSlot --> Retrieve: slot taken
    Retrieve --> Answer: help articles retrieved
    Answer --> Answered: model returned
    Answer --> Failed: model raised an exception
    Answered --> Released: mask reply
    Failed --> Released: reported as failed
    Released --> [*]
    Shed --> [*]
    Denied --> [*]
```
