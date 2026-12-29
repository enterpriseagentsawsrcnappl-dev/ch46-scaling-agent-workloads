"""Retail support agent: a plain function-calling loop (no workflow gate, so no LangGraph).

Per request: check the caller's role -> take a model slot from admission (the account quota) ->
retrieve help articles -> answer. If the quota is full the request is shed with a clear message,
never dropped silently. A model failure is reported as a failure, not as an answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import Settings
from app.llm import ChatModel
from app.store import Store
from app.tools import ROLES_CAN_SUBMIT, Admission, get_principal, mask_sensitive, search_articles


@dataclass
class Reply:
    status: str                      # answered | shed | denied | failed
    answer: str
    retry_after_s: int | None = None
    trace: list[str] = field(default_factory=list)


class SupportAgent:
    def __init__(self, store: Store, model: ChatModel, admission: Admission, settings: Settings) -> None:
        self._store = store
        self._model = model
        self._admission = admission
        self._settings = settings

    def handle(self, principal_id: str | None, question: str) -> Reply:
        trace: list[str] = []
        principal = get_principal(self._store, principal_id)
        if principal is None or principal["role"] not in ROLES_CAN_SUBMIT:
            trace.append("denied")
            return Reply(status="denied", answer="This caller may not submit requests.", trace=trace)

        if not self._admission.try_acquire():
            trace.append("shed:quota_full")
            return Reply(
                status="shed", retry_after_s=self._settings.retry_after_s, trace=trace,
                answer=("We are receiving more requests than we can serve right now. Your request was not "
                        f"processed. Please try again in {self._settings.retry_after_s} seconds."),
            )
        try:
            context = search_articles(self._store, question)
            trace.append(f"articles:{len(context)}")
            answer = self._model.answer(question, context)
            trace.append("model:answered")
            return Reply(status="answered", answer=mask_sensitive(answer), trace=trace)
        except Exception as exc:  # reported as failure, never as a success
            trace.append(f"model:error:{type(exc).__name__}")
            return Reply(status="failed", answer="The request failed. Please try again.", trace=trace)
        finally:
            self._admission.release()
