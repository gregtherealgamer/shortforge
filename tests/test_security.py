from fastapi.testclient import TestClient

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
