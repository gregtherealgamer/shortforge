import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app


def test_rejects_unsupported_upload_extension():
    client = TestClient(app)
    response = client.post(
        "/api/jobs",
        files={"file": ("payload.txt", b"not a video", "text/plain")},
    )
    assert response.status_code == 415


def test_rejects_empty_video_upload():
    client = TestClient(app)
    response = client.post(
        "/api/jobs",
        files={"file": ("empty.mp4", b"", "video/mp4")},
    )
    assert response.status_code == 400


def test_rejects_traversal_job_id():
    client = TestClient(app)
    response = client.get("/api/jobs/../../etc/passwd")
    assert response.status_code in (404, 422)


def test_clip_file_route_rejects_unexpected_names():
    client = TestClient(app)
    response = client.get("/files/0123456789ab/../../README.md")
    assert response.status_code in (404, 422)


def test_optional_api_key_protects_jobs_and_sets_httponly_cookie(monkeypatch):
    monkeypatch.setattr(main, "SHORTFORGE_API_KEY", "test-secret-key")
    client = TestClient(app)
    assert client.get("/api/health").json()["auth_required"] is True
    assert client.get("/api/jobs").status_code == 401
    assert client.post("/api/auth", json={"api_key": "wrong"}).status_code == 401

    login = client.post("/api/auth", json={"api_key": "test-secret-key"})
    assert login.status_code == 200
    assert "httponly" in login.headers.get("set-cookie", "").lower()
    assert client.get("/api/jobs").status_code == 200

    logout = client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert client.get("/api/jobs").status_code == 401


def test_clip_edit_rejects_trim_outside_original_clip(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"placeholder")
    job = {
        "id": "0123456789ab",
        "status": "completed",
        "source_path": str(source),
        "options": {"aspect_ratio": "9:16"},
        "transcript_words": [],
        "clips": [{"start": 10.0, "end": 30.0, "score": 70}],
    }
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    client = TestClient(app)
    response = client.post(
        "/api/jobs/0123456789ab/clips/1/render",
        json={"start": 4, "end": 25},
    )
    assert response.status_code == 400


def test_clip_edit_calls_renderer_and_saves_edit_settings(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"placeholder")
    job = {
        "id": "0123456789ab",
        "status": "completed",
        "source_path": str(source),
        "options": {"aspect_ratio": "9:16"},
        "transcript_words": [],
        "clips": [{"start": 10.0, "end": 30.0, "score": 70}],
    }
    saved = []
    calls = []
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    monkeypatch.setattr(main, "save_job", lambda value: saved.append(value.copy()))
    monkeypatch.setattr(
        main, "render_clip",
        lambda **kwargs: calls.append(kwargs) or {
            "url": "/files/0123456789ab/clip_01_edited.mp4",
            "subtitle_url": None,
            "start": 12.0, "end": 28.0, "duration": 16.0,
        },
    )
    client = TestClient(app)
    response = client.post(
        "/api/jobs/0123456789ab/clips/1/render",
        json={"start": 12, "end": 28, "title": "Edited title", "burn_captions": False},
    )
    assert response.status_code == 200
    assert calls[0]["title"] == "Edited title"
    assert response.json()["clip"]["edited_url"].endswith("clip_01_edited.mp4")
    assert saved
    assert saved[-1]["clips"][0]["edit_settings"]["start"] == 12


def test_clip_edit_rejects_broll_range_outside_clip(monkeypatch, tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"placeholder")
    job = {
        "id": "0123456789ab",
        "status": "completed",
        "source_path": str(source),
        "options": {"aspect_ratio": "9:16"},
        "transcript_words": [],
        "clips": [{"start": 10.0, "end": 30.0, "score": 70}],
    }
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    client = TestClient(app)
    response = client.post(
        "/api/jobs/0123456789ab/clips/1/render",
        json={"broll_start": 2, "broll_end": 40},
    )
    assert response.status_code == 400
