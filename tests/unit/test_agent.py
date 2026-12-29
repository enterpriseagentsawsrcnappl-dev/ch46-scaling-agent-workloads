from app.agent import SupportAgent
from app.llm import OfflineModel
from app.tools import Admission


def test_known_service_identity_gets_an_answer_from_articles(agent):
    reply = agent.handle("svc-support-agent", "where is my order")
    assert reply.status == "answered"
    assert "model:answered" in reply.trace


def test_unknown_principal_is_denied_without_answering(agent):
    reply = agent.handle("nobody", "where is my order")
    assert reply.status == "denied"


def test_shed_request_gets_a_clear_message_not_silence(store, settings):
    adm = Admission(settings.model_quota)
    for _ in range(settings.model_quota):
        adm.try_acquire()
    agent = SupportAgent(store, OfflineModel(), adm, settings)
    reply = agent.handle("svc-support-agent", "return policy")
    assert reply.status == "shed"
    assert str(settings.retry_after_s) in reply.answer and reply.retry_after_s == settings.retry_after_s


def test_model_failure_is_reported_as_failed_and_releases_quota(store, settings):
    class Broken(OfflineModel):
        def answer(self, question, context):
            raise TimeoutError("model timed out")

    adm = Admission(1)
    agent = SupportAgent(store, Broken(), adm, settings)
    reply = agent.handle("svc-support-agent", "return policy")
    assert reply.status == "failed" and "model:error:TimeoutError" in reply.trace
    assert adm.in_flight == 0


def test_replies_mask_card_numbers(store, settings):
    class Echo(OfflineModel):
        def answer(self, question, context):
            return "Card 4111 1111 1111 1111 was used."

    agent = SupportAgent(store, Echo(), Admission(1), settings)
    assert "4111 1111 1111 1111" not in agent.handle("svc-support-agent", "refund").answer
