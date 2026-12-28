from app import storage


def test_jobs_survive_database_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "projects.sqlite3")
    storage.init_db()
    job = {
        "id": "0123456789ab",
        "status": "processing",
        "created_at": "2026-12-27T10:00:00+00:00",
        "progress": 35,
        "source_path": "/tmp/source.mp4",
        "clips": [],
    }
    storage.save_job(job)
    loaded = storage.get_job(job["id"])
    assert loaded == job


def test_recovery_requeues_interrupted_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "projects.sqlite3")
    storage.init_db()
    for status, job_id in [("processing", "aaaaaaaaaaaa"), ("completed", "bbbbbbbbbbbb")]:
        storage.save_job({
            "id": job_id,
            "status": status,
            "created_at": "2026-12-27T10:00:00+00:00",
            "progress": 80,
            "message": "Working",
        })
    recovered = storage.recover_interrupted_jobs()
    assert recovered == ["aaaaaaaaaaaa"]
    restored = storage.get_job("aaaaaaaaaaaa")
    assert restored["status"] == "queued"
    assert restored["progress"] == 0
    assert storage.get_job("bbbbbbbbbbbb")["status"] == "completed"
