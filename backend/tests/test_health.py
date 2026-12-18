
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    data = response.json()
    assert data["application"] == "TalentOrbit"
    assert data["message"] == "TalentOrbit API is running."


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["application"] == "TalentOrbit"
    assert "commit" in data


def test_api_v1_endpoint():
    response = client.get("/api/v1")

    assert response.status_code == 200
    data = response.json()
    assert data["message"] == "TalentOrbit API v1 is ready."
    assert data["version"] == "0.1.0"


def test_unknown_endpoint_returns_404():
    response = client.get("/this-endpoint-does-not-exist")

    assert response.status_code == 404
