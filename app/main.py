from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .pipeline import process_video

ROOT = Path(__file__).resolve().parent.parent
STORAGE = Path(os.getenv("STORAGE_DIR", ROOT / "storage")).resolve()
UPLOADS = STORAGE / "uploads"
CLIPS = STORAGE / "clips"
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "2048"))
ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}

for directory in (UPLOADS, CLIPS):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="ShortForge",
    version="0.1.0",
    description="A local-first, open-source long-video-to-shorts studio",
)
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")

_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=max(1, int(os.getenv("WORKERS", "1"))))


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key != "source_path"}


def _run_job(job_id: str) -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["status"] = "processing"
        job["message"] = "Inspecting video and finding candidate moments…"
    try:
        results = process_video(
            source_path=Path(job["source_path"]),
            job_id=job_id,
            output_dir=CLIPS / job_id,
            options=job["options"],
        )
        with _jobs_lock:
            job = _jobs[job_id]
            job["status"] = "completed"
            job["message"] = f"Created {len(results['clips'])} clip(s)."
            job["duration"] = results.get("duration")
            job["transcript"] = results.get("transcript", "")
            job["clips"] = results["clips"]
    except Exception as exc:
        logging.exception("Processing failed for job %s", job_id)
        with _jobs_lock:
            if job_id in _jobs:
                _jobs[job_id]["status"] = "failed"
                _jobs[job_id]["message"] = str(exc)[:600]


@app.get("/", response_class=HTMLResponse)
async def home() -> FileResponse:
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "name": "ShortForge"}


@app.post("/api/jobs")
async def create_job(
    file: UploadFile = File(...),
    clip_count: int = Form(8),
    min_seconds: int = Form(20),
    max_seconds: int = Form(50),
    aspect_ratio: str = Form("9:16"),
    prompt: str = Form(""),
    language: str = Form("auto"),
) -> dict[str, Any]:
    extension = Path(file.filename or "video.mp4").suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported video extension: {extension or '(none)'}")
    if not 1 <= clip_count <= 30:
        raise HTTPException(400, "Clip count must be between 1 and 30.")
    if not 8 <= min_seconds <= max_seconds <= 180:
        raise HTTPException(400, "Clip duration must be 8–180 seconds, with minimum ≤ maximum.")
    if aspect_ratio not in {"9:16", "1:1", "4:5", "16:9"}:
        raise HTTPException(400, "Unsupported aspect ratio.")

    job_id = uuid.uuid4().hex[:12]
    destination = UPLOADS / f"{job_id}{extension}"
    total = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(413, f"Upload exceeds the {MAX_UPLOAD_MB} MB limit.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    options = {
        "clip_count": clip_count,
        "min_seconds": min_seconds,
        "max_seconds": max_seconds,
        "aspect_ratio": aspect_ratio,
        "prompt": prompt.strip(),
        "language": language,
    }
    job = {
        "id": job_id,
        "filename": Path(file.filename or "video").name,
        "status": "queued",
        "message": "Queued for processing…",
        "progress": 0,
        "created_at": __import__("datetime").datetime.now().astimezone().isoformat(),
        "options": options,
        "source_path": str(destination),
        "clips": [],
    }
    with _jobs_lock:
        _jobs[job_id] = job
    _executor.submit(_run_job, job_id)
    return _public_job(job)


@app.get("/api/jobs")
async def list_jobs() -> list[dict[str, Any]]:
    with _jobs_lock:
        ordered = sorted(_jobs.values(), key=lambda item: item["created_at"], reverse=True)
        return [_public_job(job) for job in ordered]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, Any]:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Project not found.")
        return _public_job(job)


@app.get("/files/{job_id}/{filename}")
async def get_clip(job_id: str, filename: str) -> FileResponse:
    if not (
        job_id.isalnum()
        and filename.startswith("clip_")
        and filename.endswith(".mp4")
        and filename[5:-4].isdigit()
    ):
        raise HTTPException(404, "File not found.")
    directory = (CLIPS / job_id).resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(path, media_type="video/mp4", filename=filename)


@app.get("/subtitles/{job_id}/{filename}")
async def get_subtitle(job_id: str, filename: str) -> FileResponse:
    if not (
        job_id.isalnum()
        and filename.startswith("clip_")
        and filename.endswith(".srt")
        and filename[5:-4].isdigit()
    ):
        raise HTTPException(404, "Subtitle not found.")
    directory = (CLIPS / job_id).resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(404, "Subtitle not found.")
    return FileResponse(path, media_type="application/x-subrip", filename=filename)


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str) -> dict[str, bool]:
    with _jobs_lock:
        job = _jobs.pop(job_id, None)
    if not job:
        raise HTTPException(404, "Project not found.")
    Path(job["source_path"]).unlink(missing_ok=True)
    shutil.rmtree(CLIPS / job_id, ignore_errors=True)
    return {"deleted": True}
