SRE = {"X-Principal": "sre-01"}
SUPPORT = {"X-Principal": "support-mgr-01"}


def test_health_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_missing_principal_is_unauthenticated(client):
    r = client.post("/v1/requests", json={"question": "order status"})
    assert r.status_code == 403
    assert client.get("/v1/policy").status_code == 401


def test_support_request_is_answered(client):
    r = client.post("/v1/requests", json={"question": "where is my order"}, headers={"X-Principal": "svc-support-agent"})
    assert r.status_code == 200 and r.json()["status"] == "answered"


def test_empty_question_is_rejected_with_validation_error(client):
    r = client.post("/v1/requests", json={"question": ""}, headers={"X-Principal": "svc-support-agent"})
    assert r.status_code == 422


def test_support_manager_cannot_change_scaling(client):
    r = client.post("/v1/scaling/evaluate", json={"current_instances": 2, "queue_depth": 9, "shed": 1}, headers=SUPPORT)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"


def test_sre_gets_a_scaling_decision(client):
    r = client.post("/v1/scaling/evaluate", json={"current_instances": 2, "queue_depth": 9, "shed": 1}, headers=SRE)
    assert r.status_code == 200 and r.json()["desired_instances"] == 6


def test_simulation_records_minutes_and_reports_p95(client):
    r = client.post("/v1/load-tests/simulate", json={}, headers=SRE)
    assert r.status_code == 200 and r.json()["p95_ms"] < 4000
    minutes = client.get("/v1/capacity/minutes", headers=SUPPORT).json()
    assert minutes and "throttled" in minutes[0]


def test_policy_endpoint_shows_quota(client):
    assert client.get("/v1/policy", headers=SRE).json()["model_quota"] == 8


def test_openapi_documents_every_route(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/requests", "/v1/policy", "/v1/scaling/evaluate", "/v1/load-tests/simulate", "/v1/capacity/minutes"):
        assert path in spec["paths"]
        assert "summary" in next(iter(spec["paths"][path].values()))
