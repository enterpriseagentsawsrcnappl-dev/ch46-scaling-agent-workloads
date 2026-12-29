import pytest

from app.tools import (
    Admission, AccessDenied, ScalePolicy, authorize, capacity_report, next_instances, queue_bound,
    record_timeline, scaling_decision, search_articles, simulate, standard_peak_profile, summarize,
)
from app.store import MemoryStore


def test_queue_bound_grows_with_instances(policy):
    assert queue_bound(2, 2.5) == 5 and queue_bound(12, 2.5) == 30


def test_scale_up_adds_a_step_when_requests_are_shed(policy):
    assert next_instances(2, policy, queue_after=0, shed=3, bound=5) == 6


def test_scale_up_is_capped_at_max_instances(policy):
    assert next_instances(11, policy, queue_after=20, shed=1, bound=30) == policy.max_instances


def test_scale_down_one_instance_per_tick_when_idle(policy):
    assert next_instances(12, policy, queue_after=0, shed=0, bound=30) == 11
    assert next_instances(2, policy, queue_after=0, shed=0, bound=5) == 2


def test_simulation_never_admits_more_than_the_queue_bound(policy):
    timeline = simulate(policy, [10.0] * 30)
    for t in timeline:
        assert t["accepted"] + t["shed"] == t["arrivals"]
        assert t["queue_depth"] <= queue_bound(t["instances"], policy.max_wait_s)


def test_summarize_reports_peak_and_scale_times(policy):
    timeline = simulate(policy, standard_peak_profile())
    s = summarize(timeline, policy)
    assert s["peak_instances"] == policy.max_instances
    assert s["scale_up_seconds"] is not None and s["scale_down_seconds"] is not None


def test_scaling_decision_explains_its_reason(policy):
    d = scaling_decision(2, queue_depth=50, shed=10, policy=policy)
    assert d["desired_instances"] == 6 and d["reason"].startswith("scale up")


def test_authorize_denies_unknown_and_wrong_roles(store):
    with pytest.raises(AccessDenied) as unknown:
        authorize(store, "nobody", {"sre"})
    assert unknown.value.code == "unauthenticated"
    with pytest.raises(AccessDenied) as wrong:
        authorize(store, "finance-01", {"sre"})
    assert wrong.value.code == "forbidden"


def test_search_articles_returns_matching_help_text(store):
    hits = search_articles(store, "where is my order tracking")
    assert "Track your order" in hits[0]


def test_admission_refuses_beyond_the_limit():
    adm = Admission(2)
    assert adm.try_acquire() and adm.try_acquire()
    assert not adm.try_acquire()
    adm.release()
    assert adm.try_acquire()


def test_capacity_records_per_minute(policy):
    s = MemoryStore()
    record_timeline(s, simulate(policy, standard_peak_profile()), policy.tick_s)
    minutes = capacity_report(s)
    assert minutes and all({"accepted", "shed", "throttled", "p95_ms"} <= m.keys() for m in minutes)
