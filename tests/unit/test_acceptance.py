"""PRD-CH46 acceptance criteria that run offline, on the deterministic synthetic load model."""

import threading

from app.agent import SupportAgent
from app.llm import OfflineModel
from app.tools import Admission, ScalePolicy, queue_bound, simulate, standard_peak_profile, summarize


def test_load_test_at_10x_baseline_keeps_p95_under_4_seconds(policy):
    summary = summarize(simulate(policy, standard_peak_profile(1.0, 10)), policy)
    assert summary["p95_ms"] < 4000


def test_no_request_fails_silently_and_shed_requests_get_a_message(policy, store, settings):
    timeline = simulate(policy, standard_peak_profile(1.0, 10))
    assert sum(t["shed"] for t in timeline) > 0          # the ramp does shed, which is the point
    assert all(t["accepted"] + t["shed"] == t["arrivals"] for t in timeline)
    adm = Admission(1)
    adm.try_acquire()
    reply = SupportAgent(store, OfflineModel(), adm, settings).handle("svc-support-agent", "order status")
    assert reply.status == "shed" and "try again" in reply.answer


def test_scale_up_to_peak_completes_under_3_minutes(policy):
    summary = summarize(simulate(policy, standard_peak_profile(1.0, 10)), policy)
    assert summary["scale_up_seconds"] < 180


def test_scale_down_returns_to_baseline_cost_within_30_minutes(policy):
    summary = summarize(simulate(policy, standard_peak_profile(1.0, 10)), policy)
    assert summary["back_to_baseline"] is True
    assert summary["scale_down_seconds"] is not None and summary["scale_down_seconds"] <= 30 * 60


def test_concurrent_model_calls_never_exceed_the_account_quota(store, settings):
    class Slow(OfflineModel):
        def __init__(self):
            self.peak = 0
            self.current = 0
            self.lock = threading.Lock()

        def answer(self, question, context):
            with self.lock:
                self.current += 1
                self.peak = max(self.peak, self.current)
            threading.Event().wait(0.002)
            with self.lock:
                self.current -= 1
            return "ok"

    model = Slow()
    agent = SupportAgent(store, model, Admission(3), settings)
    threads = [threading.Thread(target=agent.handle, args=("svc-support-agent", "order status")) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert model.peak <= 3


def test_queue_bound_guarantees_the_latency_budget(policy):
    for instances in range(policy.min_instances, policy.max_instances + 1):
        assert queue_bound(instances, policy.max_wait_s) / instances <= policy.max_wait_s + 1
