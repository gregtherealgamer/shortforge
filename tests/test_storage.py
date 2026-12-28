from cryptography.fernet import Fernet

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


def test_oauth_state_is_one_time_and_expiry_is_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "integrations.sqlite3")
    storage.init_db()
    storage.save_oauth_state("state-once", "youtube", 200)

    assert storage.consume_oauth_state("state-once", 199) == "youtube"
    assert storage.consume_oauth_state("state-once", 199) is None

    storage.save_oauth_state("state-expired", "youtube", 200)
    assert storage.consume_oauth_state("state-expired", 200) is None


def test_integration_tokens_are_stored_as_opaque_ciphertext(tmp_path, monkeypatch):
    from app.integrations.crypto import decrypt_tokens, encrypt_tokens

    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "integrations.sqlite3")
    monkeypatch.setenv("SHORTFORGE_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    storage.init_db()
    raw_token = '{"access_token":"sensitive-test-token"}'
    encrypted = encrypt_tokens(raw_token)

    storage.save_integration_tokens("youtube", encrypted, "2026-12-28T00:00:00+00:00")

    stored = storage.get_integration_tokens("youtube")
    assert stored == encrypted
    assert "sensitive-test-token" not in stored
    assert decrypt_tokens(stored) == raw_token
