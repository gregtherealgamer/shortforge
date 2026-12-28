from fastapi.testclient import TestClient

import app.main as main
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


def test_project_status_does_not_expose_word_timestamps(monkeypatch):
    job = {
        "id": "abc123abc123",
        "status": "completed",
        "source_path": "/private/source.mp4",
        "transcript_words": [{"start": 1.0, "end": 1.3, "text": "Hello"}],
    }
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    response = TestClient(app).get("/api/jobs/abc123abc123")
    assert response.status_code == 200
    assert "transcript_words" not in response.json()
    assert "source_path" not in response.json()


def test_editor_data_returns_caption_words_without_local_paths(monkeypatch):
    job = {
        "id": "abc123abc123",
        "status": "completed",
        "source_path": "/private/source.mp4",
        "transcript_words": [{"start": 1.0, "end": 1.3, "text": "Hello"}],
    }
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    response = TestClient(app).get("/api/jobs/abc123abc123/editor-data")
    assert response.status_code == 200
    assert response.json()["transcript_words"] == job["transcript_words"]
    assert "source_path" not in response.json()


def test_clip_edit_passes_editor_settings_to_renderer(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic fixture")
    job = {
        "id": "abc123abc123",
        "status": "completed",
        "source_path": str(source),
        "options": {"aspect_ratio": "9:16"},
        "transcript_words": [],
        "clips": [{"start": 1.0, "end": 8.0, "duration": 7.0}],
    }
    captured = {}
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    monkeypatch.setattr(main, "save_job", lambda _job: None)
    monkeypatch.setattr(main, "CLIPS", tmp_path / "clips")

    def fake_render(**kwargs):
        captured.update(kwargs)
        return {"url": "/files/abc123abc123/clip_01_edited.mp4", "subtitle_url": None}

    monkeypatch.setattr(main, "render_clip", fake_render)
    client = TestClient(app)
    response = client.post(
        "/api/jobs/abc123abc123/clips/1/render",
        json={
            "start": 1.0,
            "end": 8.0,
            "caption_words": [{"start": 1.1, "end": 1.4, "text": "Updated"}],
            "caption_style": "bold",
            "caption_animation": "pop",
            "text_overlay": "Callout",
            "text_overlay_end": 3.0,
            "source_volume": 0.6,
            "logo_position": "top-left",
            "broll_position": "bottom-right",
            "transition": "fade",
        },
    )
    assert response.status_code == 200
    assert captured["caption_words"] == [{"start": 1.1, "end": 1.4, "text": "Updated"}]
    assert captured["caption_animation"] == "pop"
    assert captured["logo_position"] == "top-left"
    assert captured["broll_position"] == "bottom-right"
    assert captured["transition"] == "fade"


def test_clip_edit_rejects_caption_words_outside_trim(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic fixture")
    job = {
        "id": "abc123abc123",
        "status": "completed",
        "source_path": str(source),
        "options": {"aspect_ratio": "9:16"},
        "transcript_words": [],
        "clips": [{"start": 1.0, "end": 8.0, "duration": 7.0}],
    }
    monkeypatch.setattr(main, "get_job", lambda _job_id: job)
    response = TestClient(app).post(
        "/api/jobs/abc123abc123/clips/1/render",
        json={
            "start": 2.0,
            "end": 7.0,
            "caption_words": [{"start": 1.1, "end": 1.4, "text": "Outside"}],
        },
    )
    assert response.status_code == 400
    assert "caption words" in response.json()["detail"]
