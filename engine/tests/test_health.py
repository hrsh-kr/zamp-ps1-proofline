from fastapi.testclient import TestClient

from app.main import create_app


def test_health_reports_status_without_crashing():
    with TestClient(create_app()) as client:
        res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"] in {"up", "down"}
    assert body["reader_a_model"]
