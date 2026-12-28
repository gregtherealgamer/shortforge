# ShortForge

**An independent, local-first, open-source studio for turning long videos into short social clips.**

ShortForge is a clean-room implementation inspired by the general workflow of AI clipping products. It is not affiliated with, endorsed by, or a recreation of OpusClip's proprietary implementation, models, UI assets, or brand.

## Features

- Upload common video formats (MP4, MOV, MKV, WEBM, M4V, AVI).
- Local speech-to-text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper), including word timestamps and language selection.
- Candidate clip windows built around transcript/sentence boundaries.
- Transparent editorial ranking using hooks, emotional terms, questions, numbers, speech density, and optional prompt-term matches. This is **not** a prediction of reach or virality.
- Exports in 9:16, 4:5, 1:1, and 16:9 using FFmpeg.
- Burned-in captions plus downloadable SRT subtitle files.
- Browser preview and MP4 download for each clip.
- Local storage and Docker deployment.

## Quick start (Docker)

Requirements: Docker Desktop or Docker Engine with the Compose plugin.

```bash
cp .env.example .env
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000). The first processing job downloads the configured Whisper model and may take longer than later jobs. The `models/` volume caches it between container restarts.

## Run without Docker

Requirements: Python 3.11+, FFmpeg + FFprobe installed and available on `PATH`.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Optional face-aware crop anchoring
pip install -r requirements-reframe.txt
uvicorn app.main:app --reload
```

Open [http://localhost:8000](http://localhost:8000).

## Configuration

Copy `.env.example` to `.env` before using Docker Compose.

| Variable | Default | Purpose |
|---|---:|---|
| `MAX_UPLOAD_MB` | `2048` | Maximum upload size |
| `WORKERS` | `1` | Concurrent background video jobs |
| `WHISPER_MODEL` | `small` | faster-whisper model: tiny, base, small, medium, large-v3 |
| `WHISPER_DEVICE` | `cpu` | `cpu` or `cuda` when configured |
| `WHISPER_COMPUTE_TYPE` | `int8` | CTranslate2 compute type |
| `FFMPEG_PRESET` | `veryfast` | H.264 encoder preset |
| `FFMPEG_CRF` | `22` | H.264 quality (lower is higher quality/larger files) |

The default CPU configuration favors compatibility over speed. GPU acceleration requires a compatible NVIDIA runtime and matching CTranslate2 install.

## Processing pipeline

1. FFprobe reads the video's duration and dimensions.
2. faster-whisper transcribes speech and returns word-level timestamps.
3. Candidate windows are built around transcript boundaries and bounded by the requested clip duration.
4. A transparent scoring heuristic ranks each candidate.
5. FFmpeg cuts, center-crops, optionally burns in subtitles, and exports H.264/AAC MP4 files.

If faster-whisper is unavailable, ShortForge falls back to evenly spaced time windows without captions. This fallback is useful for testing the video pipeline, but it is not semantic AI selection.

## API

- `GET /api/health` — health check.
- `POST /api/jobs` — multipart upload; fields: `file`, `clip_count`, `min_seconds`, `max_seconds`, `aspect_ratio`, `prompt`, `language`.
- `GET /api/jobs` — jobs held by the current process.
- `GET /api/jobs/{id}` — project status and generated clip metadata.
- `DELETE /api/jobs/{id}` — delete a project and its files.
- `GET /files/{job_id}/{filename}` — generated MP4 download.
- `GET /subtitles/{job_id}/{filename}` — generated SRT download.

## Current limitations

This is an early-stage product, not feature parity with a commercial editing platform. The current editor supports trim-range changes, title overlays, caption placement/size, aspect ratio, optional logo overlays, and a background music bed. OpenCV face-aware anchoring is optional and uses a sampled face position per clip; it is not continuous face or active-speaker tracking.

Projects and job results are persisted in SQLite and interrupted jobs are re-queued after restart. The app still has no accounts, multi-user isolation, or authentication. Run it locally or behind an authenticated reverse proxy; never expose the unauthenticated upload API directly to the public internet. The Docker Compose port is bound to localhost by default.

## Roadmap

1. Smart reframe: face/person tracking and subject-aware crop paths.
2. Review editor: editable clip in/out points, subtitle text and styles, title overlays, logos, audio.
3. Stronger ranking: optional multimodal models, scene/audio-energy signals, configurable profiles.
4. Workflow: persistent database, Redis queue, object storage, authentication and user projects.
5. Publishing adapters using official platform APIs where permitted.
6. Extensions for B-roll, translation/dubbing, and editing-suite interchange.

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
```

## License

MIT. See [LICENSE](LICENSE). Third-party dependencies retain their own licenses. Users are responsible for having the rights and permissions needed to process and publish source videos.
