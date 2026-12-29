# Request Flow: Support Question at Peak Load

This sequence follows one question sent to `POST /v1/requests` through the caller check, the admission quota, article retrieval, the model call and the masking step. A known caller whose role may submit gets an answer; a full quota returns 503 with `Retry-After` and no model call; a model exception returns 502 with status `failed`. The admission slot is released in every path that took one.

```mermaid
sequenceDiagram
    participant Client as HTTP client
    participant API as app/main.py
    participant Agent as SupportAgent
    participant Adm as Admission
    participant Tools as app/tools.py
    participant Model as ChatModel
    Client->>API: POST /v1/requests (X-Principal)
    API->>Agent: handle(principal_id, question)
    Agent->>Tools: get_principal, role in ROLES_CAN_SUBMIT
    alt unknown principal or role not allowed
        Agent-->>API: denied
        API-->>Client: 403 forbidden
    else allowed
        Agent->>Adm: try_acquire()
        alt quota full
            Agent-->>API: shed with retry_after_s
            API-->>Client: 503 with Retry-After
        else slot taken
            Agent->>Tools: search_articles(question)
            Agent->>Model: answer(question, articles)
            alt model returns
                Agent->>Tools: mask_sensitive(answer)
                Agent-->>API: answered
                API-->>Client: 200 RequestOut
            else model raises
                Agent-->>API: failed
                API-->>Client: 502 RequestOut
            end
            Agent->>Adm: release()
        end
    end
```
