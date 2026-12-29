"""Tools for the scaling project. Plain Python; the REST API, the MCP server and the agent all call these.

Scope comes from the verified principal (roster in the store), never from the request body.
Scaling decisions are pure functions so the acceptance tests can replay a load profile.
"""

from __future__ import annotations

import math
import re
import threading
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.store import Store

SERVICE_S = 1.0          # synthetic service time per request (seconds)
MU = 1.0                 # requests per second one instance can serve (synthetic)
ROLES_CAN_SCALE = {"sre"}
ROLES_CAN_SUBMIT = {"service", "support_manager", "sre"}
ROLES_CAN_READ_CAPACITY = {"sre", "support_manager", "finance"}


class Admission:
    """Bounded counter for concurrent model calls (the account quota). Thread-safe."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._in_flight = 0
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        with self._lock:
            if self._in_flight >= self.limit:
                return False
            self._in_flight += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight


@dataclass
class ScalePolicy:
    min_instances: int
    max_instances: int
    step: int
    model_quota: int
    max_wait_s: float
    tick_s: int

    @classmethod
    def from_settings(cls, s: Settings) -> "ScalePolicy":
        return cls(s.min_instances, s.max_instances, s.scale_step, s.model_quota, s.max_wait_s, s.tick_s)


def queue_bound(instances: int, max_wait_s: float) -> int:
    """Admission bound: the queue never holds more work than max_wait_s of service at this size."""
    return math.ceil(instances * MU * max_wait_s)


def next_instances(current: int, policy: ScalePolicy, queue_after: int, shed: int, bound: int,
                   arrivals: int = 0) -> int:
    """Scale on queue depth and shed load. Scale up in steps. Scale down one instance per tick, only when the
    queue is empty and the last tick's demand fits in one fewer instance at 80% utilisation (no flapping)."""
    if shed > 0 or queue_after > bound // 2:
        return min(policy.max_instances, current + policy.step)
    fits_smaller = arrivals <= (current - 1) * MU * policy.tick_s * 0.8
    if queue_after == 0 and current > policy.min_instances and fits_smaller:
        return current - 1
    return current


def simulate(policy: ScalePolicy, profile: list[float]) -> list[dict[str, Any]]:
    """Replay a load profile (arrival rate in requests/second per tick) through admission and scaling.

    Deterministic fluid model, not a benchmark of real infrastructure. Each tick:
    the queue may hold at most max_wait_s of work at the current instance count; arrivals beyond
    what the queue and this tick's service capacity can absorb are shed with a message; the queue
    is served; the autoscaler sets the instance count for the next tick (one tick of provisioning delay).
    """
    instances = policy.min_instances
    queue = 0.0
    timeline: list[dict[str, Any]] = []
    for i, rate in enumerate(profile):
        arrivals = round(rate * policy.tick_s)
        bound = queue_bound(instances, policy.max_wait_s)
        served_cap = int(instances * MU * policy.tick_s)
        admitted = min(arrivals, max(0, bound + served_cap - int(queue)))
        shed = arrivals - admitted
        pending = queue + admitted
        served = min(pending, served_cap)
        queue = pending - served
        wait_s = queue / (instances * MU)
        latency_ms = round((SERVICE_S + wait_s) * 1000) if admitted else 0
        timeline.append({
            "tick": i, "t_s": i * policy.tick_s, "rate_rps": rate, "instances": instances,
            "arrivals": arrivals, "accepted": admitted, "shed": shed, "queue_depth": int(queue),
            "p95_ms": latency_ms, "throttled": 0,
        })
        instances = next_instances(instances, policy, int(queue), shed, bound, arrivals)
    return timeline


def standard_peak_profile(baseline_rps: float = 1.0, multiplier: int = 10) -> list[float]:
    """Synthetic retail day: baseline, a ramp to 10x, a 10x peak, then back to baseline for 30 minutes."""
    peak = baseline_rps * multiplier
    return [baseline_rps] * 10 + [baseline_rps * 2, baseline_rps * 4, baseline_rps * 7, peak]  \
        + [peak] * 20 + [baseline_rps] * 70


def summarize(timeline: list[dict[str, Any]], policy: ScalePolicy) -> dict[str, Any]:
    accepted = sum(t["accepted"] for t in timeline)
    shed = sum(t["shed"] for t in timeline)
    peak_instances = max(t["instances"] for t in timeline)
    peak_tick = max(i for i, t in enumerate(timeline) if t["instances"] == peak_instances)
    peak_start = next(i for i, t in enumerate(timeline) if t["rate_rps"] == max(x["rate_rps"] for x in timeline))
    reached = next((t["tick"] for t in timeline[peak_start:] if t["instances"] >= peak_instances), peak_start) - peak_start
    scale_down_tick = next((t["tick"] for t in timeline[peak_tick:] if t["instances"] == policy.min_instances), None)
    return {
        "accepted": accepted, "shed": shed,
        "p95_ms": max((t["p95_ms"] for t in timeline), default=0),
        "peak_instances": peak_instances,
        "scale_up_seconds": reached * policy.tick_s,  # from peak onset to peak capacity
        "scale_down_seconds": None if scale_down_tick is None else (scale_down_tick - peak_tick) * policy.tick_s,
        "back_to_baseline": timeline[-1]["instances"] == policy.min_instances,
    }


def get_principal(store: Store, principal_id: str | None) -> dict[str, Any] | None:
    if not principal_id:
        return None
    return store.get("principal", principal_id)


def search_articles(store: Store, question: str, limit: int = 2) -> list[str]:
    words = {w for w in re.findall(r"[a-z]+", question.lower()) if len(w) > 2}
    scored = []
    for article in store.list("article"):
        score = len(words & set(article["tags"]))
        if score:
            scored.append((score, article["id"], article["body"]))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [body for _, _, body in scored[:limit]]


def record_minute(store: Store, minute: int, accepted: int, shed: int, throttled: int, p95_ms: int) -> dict[str, Any]:
    return store.put("minute", {"id": f"min-{minute:06d}", "minute": minute, "accepted": accepted,
                                "shed": shed, "throttled": throttled, "p95_ms": p95_ms})


def capacity_report(store: Store) -> list[dict[str, Any]]:
    return sorted(store.list("minute"), key=lambda m: m["minute"])


def record_timeline(store: Store, timeline: list[dict[str, Any]], tick_s: int) -> None:
    """Writes one capacity record per minute (two ticks at 30 s) with accepted, shed and throttled counts."""
    per_minute = max(1, 60 // tick_s)
    for start in range(0, len(timeline), per_minute):
        chunk = timeline[start:start + per_minute]
        record_minute(store, start // per_minute, sum(t["accepted"] for t in chunk), sum(t["shed"] for t in chunk),
                      sum(t["throttled"] for t in chunk), max(t["p95_ms"] for t in chunk))


class AccessDenied(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def authorize(store: Store, principal_id: str | None, allowed_roles: set[str]) -> dict[str, Any]:
    """Deny by default: unknown principals and roles outside the allowed set get no access."""
    principal = get_principal(store, principal_id)
    if principal is None:
        raise AccessDenied("unauthenticated", "X-Principal header is missing or unknown")
    if principal["role"] not in allowed_roles:
        raise AccessDenied("forbidden", f"role '{principal['role']}' may not perform this action")
    return principal


def scaling_decision(current: int, queue_depth: int, shed: int, policy: ScalePolicy) -> dict[str, Any]:
    bound = queue_bound(current, policy.max_wait_s)
    nxt = next_instances(current, policy, queue_depth, shed, bound)
    reason = "scale up: shed or queue above half the bound" if nxt > current else (
        "scale down: idle" if nxt < current else "hold")
    return {"current_instances": current, "desired_instances": nxt, "queue_bound": bound, "reason": reason}


CARD_RE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")  # 13-19 digits, starts and ends on a digit


def mask_sensitive(text: str) -> str:
    """Mask card-like numbers before any reply or stored text is written."""
    return CARD_RE.sub(lambda m: "**** **** **** " + re.sub(r"\D", "", m.group(0))[-4:], text)
