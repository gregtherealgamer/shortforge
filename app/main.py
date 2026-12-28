from __future__ import annotations

import hmac
import logging
import os
import re
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .pipeline import process_video, render_clip
from .exports import build_fcpxml
from .storage import delete_job as db_delete_job
from .storage import get_job, list_jobs as db_list_jobs, recover_interrupted_jobs, save_job

ROOT = Path(__file__).resolve().parent.parent
STORAGE = Path(os.getenv("STORAGE_DIR", ROOT / "storage")).resolve()
UPLOADS = STORAGE / "uploads"
CLIPS = STORAGE / "clips"
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "2048")))
SHORTFORGE_API_KEY = os.getenv("SHORTFORGE_API_KEY", "").strip()
SHORTFORGE_COOKIE_SECURE = os.getenv("SHORTFORGE_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
JOB_ID_RE = re.compile(r"^[a-f0-9]{12}$")
CLIP_FILE_RE = re.compile(r"^clip_\d{2}(?:_edited)?\.mp4$")
SRT_FILE_RE = re.compile(r"^clip_\d{2}(?:_edited)?\.srt$")

for directory in (UPLOADS, CLIPS):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="ShortForge",
    version="0.2.0",
    description="A local-first, open-source long-video-to-shorts studio",
)
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")

_jobs_lock = threading.RLock()
_executor = ThreadPoolExecutor(max_workers=max(1, int(os.getenv("WORKERS", "1"))))


class AuthPayload(BaseModel):
    api_key: str = Field(min_length=1, max_length=512)


class CaptionWord(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(max_length=100)


class ClipEdit(BaseModel):
    start: float | None = Field(default=None, ge=0)
    end: float | None = Field(default=None, gt=0)
    aspect_ratio: Literal["9:16", "4:5", "1:1", "16:9"] | None = None
    burn_captions: bool = True
    caption_position: Literal["top", "middle", "bottom"] = "bottom"
    caption_font_size: int = Field(default=18, ge=12, le=48)
    title: str = Field(default="", max_length=100)
    music_volume: float = Field(default=0.18, ge=0.0, le=1.0)
    caption_text: str = Field(default="", max_length=2000)
    broll_start: float = Field(default=0.0, ge=0.0)
    broll_end: float | None = Field(default=None, gt=0.0)
    caption_words: list[CaptionWord] | None = Field(default=None, max_length=1000)
    caption_style: Literal["classic", "bold", "boxed"] = "classic"
    caption_animation: Literal["none", "fade", "pop"] = "none"
    source_volume: float = Field(default=1.0, ge=0.0, le=1.0)
    logo_position: Literal["top-left", "top-right", "bottom-left", "bottom-right"] = "bottom-right"
    broll_position: Literal["full-frame", "top-left", "top-right", "bottom-left", "bottom-right"] = "full-frame"
    text_overlay: str = Field(default="", max_length=200)
    text_overlay_start: float = Field(default=0.0, ge=0.0)
    text_overlay_end: float | None = Field(default=None, gt=0.0)
    transition: Literal["none", "fade"] = "none"


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value for key, value in job.items()
        if key not in {"source_path", "transcript_words", "music_path", "logo_path", "broll_path"}
    }


def _progress(job_id: str, value: int, message: str) -> None:
    with _jobs_lock:
        job = get_job(job_id)
        if not job:
            return
        job["progress"] = max(0, min(100, int(value)))
        job["message"] = message
        job["status"] = "processing"
        save_job(job)


def _run_job(job_id: str) -> None:
    with _jobs_lock:
        job = get_job(job_id)
        if not job:
            return
        job["status"] = "processing"
        job["progress"] = 1
        job["message"] = "Starting video analysis…"
        save_job(job)
    try:
        source = Path(job["source_path"])
        if not source.is_file():
            raise RuntimeError("The uploaded source video is missing. Please upload it again.")
        results = process_video(
            source_path=source,
            job_id=job_id,
            output_dir=CLIPS / job_id,
            options=job["options"],
            progress_callback=lambda value, message: _progress(job_id, value, message),
        )
        with _jobs_lock:
            current = get_job(job_id)
            if not current:
                return
            current["status"] = "completed"
            current["progress"] = 100
            current["message"] = f"Created {len(results['clips'])} clip(s)."
            current["duration"] = results.get("duration")
            current["transcript"] = results.get("transcript", "")
            current["transcript_words"] = results.get("transcript_words", [])
            current["video"] = {
                "width": results.get("width"),
                "height": results.get("height"),
            }
            current["clips"] = results["clips"]
            save_job(current)
    except Exception as exc:
        logging.exception("Processing failed for job %s", job_id)
        with _jobs_lock:
            current = get_job(job_id)
            if current:
                current["status"] = "failed"
                current["message"] = str(exc)[:600]
                current["progress"] = 0
                save_job(current)


@app.on_event("startup")
def resume_interrupted_jobs() -> None:
    for job_id in recover_interrupted_jobs():
        _executor.submit(_run_job, job_id)


@app.middleware("http")
async def optional_api_key_auth(request, call_next):
    public_paths = {"/api/health", "/api/auth", "/api/auth/logout"}
    protected = (
        request.url.path.startswith("/api/")
        or request.url.path.startswith("/files/")
        or request.url.path.startswith("/subtitles/")
    )
    if SHORTFORGE_API_KEY and protected and request.url.path not in public_paths:
        cookie = request.cookies.get("shortforge_session", "")
        if not cookie or not hmac.compare_digest(cookie, SHORTFORGE_API_KEY):
            return JSONResponse({"detail": "Authentication required. Sign in with your ShortForge API key."}, status_code=401)
    return await call_next(request)


@app.post("/api/auth")
async def login(payload: AuthPayload, response: Response):
    if not SHORTFORGE_API_KEY:
        return {"status": "disabled", "message": "API key authentication is not configured."}
    if not hmac.compare_digest(payload.api_key, SHORTFORGE_API_KEY):
        raise HTTPException(401, "Invalid API key.")
    response.set_cookie(
        key="shortforge_session",
        value=SHORTFORGE_API_KEY,
        httponly=True,
        secure=SHORTFORGE_COOKIE_SECURE,
        samesite="lax",
        max_age=60 * 60 * 24 * 14,
        path="/",
    )
    return {"status": "ok"}


@app.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie("shortforge_session", path="/")
    return {"status": "ok"}


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "name": "ShortForge", "version": "0.2.0", "auth_required": bool(SHORTFORGE_API_KEY)}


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
    original_name = Path(file.filename or "video.mp4").name
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported video extension: {extension or '(none)'}")
    if not 1 <= clip_count <= 30:
        raise HTTPException(400, "Clip count must be between 1 and 30.")
    if not 8 <= min_seconds <= max_seconds <= 180:
        raise HTTPException(400, "Clip duration must be 8–180 seconds, with minimum ≤ maximum.")
    if aspect_ratio not in {"9:16", "1:1", "4:5", "16:9"}:
        raise HTTPException(400, "Unsupported aspect ratio.")
    if language != "auto" and not re.fullmatch(r"[a-z]{2,3}", language):
        raise HTTPException(400, "Language must be 'auto' or a language code such as 'en'.")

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
        if total == 0:
            raise HTTPException(400, "The uploaded file is empty.")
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
        "prompt": prompt.strip()[:2000],
        "language": language,
    }
    job = {
        "id": job_id,
        "filename": original_name,
        "status": "queued",
        "message": "Queued for processing…",
        "progress": 0,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "options": options,
        "source_path": str(destination),
        "clips": [],
    }
    with _jobs_lock:
        save_job(job)
    _executor.submit(_run_job, job_id)
    return _public_job(job)


@app.get("/api/jobs")
async def list_jobs() -> list[dict[str, Any]]:
    return [_public_job(job) for job in db_list_jobs()]


@app.get("/api/jobs/{job_id}")
async def get_project(job_id: str) -> dict[str, Any]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Project not found.")
    return _public_job(job)


@app.get("/api/jobs/{job_id}/editor-data")
async def get_editor_data(job_id: str) -> dict[str, Any]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Project not found.")
    if job["status"] != "completed":
        raise HTTPException(409, "Wait until the project finishes processing before editing clips.")
    return {"transcript_words": job.get("transcript_words", [])}


@app.get("/api/jobs/{job_id}/timeline.fcpxml")
def export_timeline(job_id: str) -> Response:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Project not found.")
    if job["status"] != "completed":
        raise HTTPException(409, "Wait until the project finishes processing before exporting the timeline.")
    try:
        xml = build_fcpxml(job)
    except FileNotFoundError as exc:
        raise HTTPException(410, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(
        content=xml,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="shortforge-{job_id}.fcpxml"'},
    )


@app.post("/api/jobs/{job_id}/clips/{clip_number}/render")
def edit_clip(job_id: str, clip_number: int, edit: ClipEdit) -> dict[str, Any]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Project not found.")
    if job["status"] != "completed":
        raise HTTPException(409, "Wait until the project finishes processing before editing clips.")
    clips = job.get("clips", [])
    if clip_number < 1 or clip_number > len(clips):
        raise HTTPException(404, "Clip not found.")

    clip = clips[clip_number - 1]
    start = clip["start"] if edit.start is None else edit.start
    end = clip["end"] if edit.end is None else edit.end
    if start < clip["start"] or end > clip["end"] or end - start < 3:
        raise HTTPException(400, "Edited times must stay within the selected clip and leave at least 3 seconds.")
    if end - start > 180:
        raise HTTPException(400, "Edited clips cannot exceed 180 seconds.")
    if edit.text_overlay_start > end - start or (
        edit.text_overlay_end is not None
        and (edit.text_overlay_end <= edit.text_overlay_start or edit.text_overlay_end > end - start)
    ):
        raise HTTPException(400, "Text overlay timing must fit inside the edited clip duration.")
    if edit.caption_words is not None:
        previous_start = start
        for word in edit.caption_words:
            if word.start < start or word.end > end or word.end <= word.start or word.start < previous_start:
                raise HTTPException(400, "Edited caption words must be ordered and fit inside the selected clip.")
            previous_start = word.start
    if edit.broll_start > end - start or (
        edit.broll_end is not None
        and (edit.broll_end <= edit.broll_start or edit.broll_end > end - start)
    ):
        raise HTTPException(400, "B-roll timing must fit inside the edited clip duration.")

    output_dir = CLIPS / job_id
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"clip_{clip_number:02}_edited.mp4"
    source = Path(job["source_path"])
    if not source.is_file():
        raise HTTPException(410, "Original source is no longer available. Re-upload the video to edit.")

    try:
        rendered = render_clip(
            source_path=source,
            output_path=output_path,
            start=start,
            end=end,
            aspect_ratio=edit.aspect_ratio or job["options"]["aspect_ratio"],
            words=job.get("transcript_words", []),
            burn_captions=edit.burn_captions,
            caption_position=edit.caption_position,
            caption_font_size=edit.caption_font_size,
            title=edit.title,
            logo_path=Path(job["logo_path"]) if job.get("logo_path") else None,
            music_path=Path(job["music_path"]) if job.get("music_path") else None,
            music_volume=edit.music_volume,
            broll_path=Path(job["broll_path"]) if job.get("broll_path") else None,
            broll_start=edit.broll_start,
            broll_end=edit.broll_end,
            caption_text=edit.caption_text,
            caption_words=[
                word.model_dump() for word in edit.caption_words
            ] if edit.caption_words is not None else None,
            caption_style=edit.caption_style,
            caption_animation=edit.caption_animation,
            source_volume=edit.source_volume,
            logo_position=edit.logo_position,
            broll_position=edit.broll_position,
            text_overlay=edit.text_overlay,
            text_overlay_start=edit.text_overlay_start,
            text_overlay_end=edit.text_overlay_end,
            transition=edit.transition,
        )
    except Exception as exc:
        logging.exception("Clip edit failed for %s/%s", job_id, clip_number)
        raise HTTPException(422, f"Could not render this edit: {str(exc)[:400]}") from exc

    clip["edited_url"] = rendered["url"]
    clip["edit_settings"] = edit.model_dump()
    clip["edit_settings"]["start"] = start
    clip["edit_settings"]["end"] = end
    save_job(job)
    return {"clip": clip, "edited": rendered}


@app.post("/api/jobs/{job_id}/logo")
async def upload_logo(job_id: str, file: UploadFile = File(...)) -> dict[str, str]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job or job["status"] != "completed":
        raise HTTPException(409, "A completed project is required before adding a logo.")
    extension = Path(file.filename or "").suffix.lower()
    if extension not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(415, "Logo must be a PNG, JPG, or WEBP image.")
    signature = await file.read(16)
    valid = (
        signature.startswith(bytes.fromhex("89504e470d0a1a0a"))
        or signature.startswith(bytes.fromhex("ffd8ff"))
        or (signature.startswith(b"RIFF") and signature[8:12] == b"WEBP")
    )
    if not valid:
        raise HTTPException(415, "The uploaded logo is not a supported image file.")
    destination = UPLOADS / f"{job_id}_logo{extension}"
    total = len(signature)
    try:
        with destination.open("wb") as output:
            output.write(signature)
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 10 * 1024 * 1024:
                    raise HTTPException(413, "Logo must be 10 MB or smaller.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    with _jobs_lock:
        job["logo_path"] = str(destination)
        save_job(job)
    return {"status": "ok", "message": "Logo saved for future clip renders."}


@app.post("/api/jobs/{job_id}/music")
async def upload_music(job_id: str, file: UploadFile = File(...)) -> dict[str, str]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job or job["status"] != "completed":
        raise HTTPException(409, "A completed project is required before adding music.")
    extension = Path(file.filename or "").suffix.lower()
    if extension not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}:
        raise HTTPException(415, "Music must be MP3, WAV, M4A, AAC, OGG, or FLAC.")
    destination = UPLOADS / f"{job_id}_music{extension}"
    total = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 100 * 1024 * 1024:
                    raise HTTPException(413, "Music file must be 100 MB or smaller.")
                output.write(chunk)
        if total == 0:
            raise HTTPException(400, "The music file is empty.")
        from .pipeline import probe_audio
        probe_audio(destination)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(415, "The uploaded file does not contain readable audio.") from exc
    finally:
        await file.close()
    with _jobs_lock:
        job["music_path"] = str(destination)
        save_job(job)
    return {"status": "ok", "message": "Background music saved for future clip renders."}


@app.post("/api/jobs/{job_id}/broll")
async def upload_broll(job_id: str, file: UploadFile = File(...)) -> dict[str, str]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    job = get_job(job_id)
    if not job or job["status"] != "completed":
        raise HTTPException(409, "A completed project is required before adding B-roll.")
    extension = Path(file.filename or "").suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "B-roll must be a supported video file.")
    destination = UPLOADS / f"{job_id}_broll{extension}"
    total = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 200 * 1024 * 1024:
                    raise HTTPException(413, "B-roll file must be 200 MB or smaller.")
                output.write(chunk)
        if total == 0:
            raise HTTPException(400, "The B-roll file is empty.")
        # Reject arbitrary data renamed with a video extension before it reaches FFmpeg.
        from .pipeline import probe_video
        probe_video(destination)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(415, "The uploaded B-roll file is not a readable video.") from exc
    finally:
        await file.close()
    with _jobs_lock:
        job["broll_path"] = str(destination)
        save_job(job)
    return {"status": "ok", "message": "B-roll video saved for clip overlays."}


@app.get("/files/{job_id}/{filename}")
async def get_clip(job_id: str, filename: str) -> FileResponse:
    if not JOB_ID_RE.fullmatch(job_id) or not CLIP_FILE_RE.fullmatch(filename):
        raise HTTPException(404, "File not found.")
    directory = (CLIPS / job_id).resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(path, media_type="video/mp4", filename=filename)


@app.get("/subtitles/{job_id}/{filename}")
async def get_subtitle(job_id: str, filename: str) -> FileResponse:
    if not JOB_ID_RE.fullmatch(job_id) or not SRT_FILE_RE.fullmatch(filename):
        raise HTTPException(404, "Subtitle not found.")
    directory = (CLIPS / job_id).resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(404, "Subtitle not found.")
    return FileResponse(path, media_type="application/x-subrip", filename=filename)


@app.delete("/api/jobs/{job_id}")
async def delete_project(job_id: str) -> dict[str, bool]:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Project not found.")
    with _jobs_lock:
        job = get_job(job_id)
        if not job:
            raise HTTPException(404, "Project not found.")
        if job["status"] in {"queued", "processing"}:
            raise HTTPException(409, "Cannot delete a project while it is processing.")
        deleted = db_delete_job(job_id)
    if not deleted:
        raise HTTPException(404, "Project not found.")
    Path(deleted["source_path"]).unlink(missing_ok=True)
    for asset_key in ("logo_path", "music_path", "broll_path"):
        if deleted.get(asset_key):
            Path(deleted[asset_key]).unlink(missing_ok=True)
    shutil.rmtree(CLIPS / job_id, ignore_errors=True)
    return {"deleted": True}
