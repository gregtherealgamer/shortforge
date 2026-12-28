from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint():
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["name"] == "ShortForge"
    assert "auth_required" in response.json()


def test_homepage_serves_app():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "shortforge" in response.text.lower()
