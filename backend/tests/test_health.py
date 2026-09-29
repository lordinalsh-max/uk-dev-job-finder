from fastapi.testclient import TestClient

from jobfinder import __version__
from jobfinder.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert "server_time" in body


def test_openapi_exposes_health_operation() -> None:
    schema = app.openapi()

    assert schema["paths"]["/health"]["get"]["operationId"] == "getHealth"
