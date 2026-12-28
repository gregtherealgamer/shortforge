import json
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from cryptography.fernet import Fernet

from app import storage
from app.integrations import oauth
from app.integrations.crypto import decrypt_tokens
from app.main import app


def test_integration_catalog_marks_provider_operations_unimplemented(monkeypatch):
    monkeypatch.setattr(storage, "list_connected_integrations", lambda: set())
    response = TestClient(app).get("/api/integrations")

    assert response.status_code == 200
    integrations = {item["id"]: item for item in response.json()["integrations"]}
    assert set(integrations) == {
        "youtube", "tiktok", "instagram_reels", "google_drive", "google_translate", "voice_dubbing",
    }
    assert integrations["youtube"]["api_operations"] == "not_implemented"
    assert integrations["voice_dubbing"]["oauth_supported"] is False
    assert integrations["voice_dubbing"]["configured"] is False


def test_authorization_url_uses_provider_scopes_state_and_redirect(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("SHORTFORGE_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(storage, "save_oauth_state", lambda *_args: None)
    response = TestClient(app).post("/api/integrations/youtube/authorize")

    assert response.status_code == 200
    parsed = urlparse(response.json()["authorization_url"])
    query = parse_qs(parsed.query)
    assert parsed.netloc == "accounts.google.com"
    assert query["scope"] == ["https://www.googleapis.com/auth/youtube.upload"]
    assert query["redirect_uri"] == ["http://localhost:8000/api/integrations/oauth/callback"]
    assert len(query["state"][0]) >= 32


def test_oauth_callback_encrypts_tokens_and_never_returns_them(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "integrations.sqlite3")
    monkeypatch.setenv("SHORTFORGE_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    storage.init_db()
    storage.save_oauth_state("s" * 40, "youtube", 4_000_000_000)
    monkeypatch.setattr(
        oauth,
        "_exchange_code",
        lambda *_args: {"access_token": "private-token", "refresh_token": "private-refresh"},
    )

    response = TestClient(app).get(
        "/api/integrations/oauth/callback",
        params={"state": "s" * 40, "code": "authorization-code"},
    )

    assert response.status_code == 200
    assert response.json() == {"provider": "youtube", "connected": True}
    persisted = storage.get_integration_tokens("youtube")
    assert persisted is not None
    assert "private-token" not in persisted
    assert "private-refresh" not in persisted
    assert decrypt_tokens(persisted) == (
        '{"access_token":"private-token","refresh_token":"private-refresh"}'
    )
    replay = TestClient(app).get(
        "/api/integrations/oauth/callback",
        params={"state": "s" * 40, "code": "authorization-code"},
    )
    assert replay.status_code == 400


def test_authorization_rejects_unconfigured_provider(monkeypatch):
    monkeypatch.delenv("TIKTOK_CLIENT_KEY", raising=False)
    monkeypatch.delenv("TIKTOK_CLIENT_SECRET", raising=False)

    response = TestClient(app).post("/api/integrations/tiktok/authorize")

    assert response.status_code == 503
    assert "TIKTOK_CLIENT_KEY" in response.json()["detail"]
    assert "TIKTOK_CLIENT_SECRET" in response.json()["detail"]


def test_authorization_fails_closed_without_token_encryption_key(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.delenv("SHORTFORGE_TOKEN_ENCRYPTION_KEY", raising=False)
    saved_states = []
    monkeypatch.setattr(storage, "save_oauth_state", lambda *args: saved_states.append(args))

    response = TestClient(app).post("/api/integrations/google_drive/authorize")

    assert response.status_code == 503
    assert "SHORTFORGE_TOKEN_ENCRYPTION_KEY" in response.json()["detail"]
    assert saved_states == []


def test_tiktok_token_exchange_uses_official_client_key_parameter(monkeypatch):
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "client-key")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "client-secret")
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps({
                "data": {"access_token": "private-token", "expires_in": 86400},
                "error": {"code": "ok"},
            }).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = request.data.decode()
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(oauth, "urlopen", fake_urlopen)
    provider = oauth.PROVIDER_BY_ID["tiktok"]

    tokens = oauth._exchange_code(provider, "auth-code", "http://localhost/callback")

    assert captured["url"] == provider.token_url
    assert "client_key=client-key" in captured["body"]
    assert "client_id=" not in captured["body"]
    assert captured["timeout"] == 15
    assert tokens["access_token"] == "private-token"
