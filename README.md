# ShortForge

**An independent, local-first, open-source studio for turning long videos into short social clips.**

ShortForge is a clean-room implementation inspired by the general workflow of AI clipping products. It is not affiliated with, endorsed by, or a recreation of OpusClip's proprietary implementation, models, UI assets, or brand.

## Features

- Upload common video formats (MP4, MOV, MKV, WEBM, M4V, AVI).
- Local speech-to-text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper), including word timestamps and language selection.
- Candidate clip windows built around transcript/sentence boundaries.
- Transparent editorial ranking using hooks, emotional terms, questions, numbers, speech density, optional prompt-term matches, and a local audio-energy signal. This is **not** a prediction of reach or virality.
- Exports in 9:16, 4:5, 1:1, and 16:9 using FFmpeg.
- Burned-in captions plus downloadable SRT subtitle files.
- Browser preview and MP4 download for each clip.
- Per-clip trim edits, title overlays, caption position/size and custom caption text.
- Optional project logo, background music mixed under original speech, and timed B-roll video overlays.
- SQLite-backed project history with interrupted-job recovery.
- Optional single-admin API key protection for non-local deployments.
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

The default CPU configuration favors compatibility over speed. GPU acceleration requires a compatible NVIDIA runtime and matching CTranslate2 install. Docker installs optional OpenCV support for face-aware per-clip crop anchoring. For local Python installs, use `pip install -r requirements-reframe.txt` to enable it.

## Optional integrations

ShortForge includes an OAuth connection foundation for YouTube, TikTok, Instagram Reels, Google Drive, and Google Cloud Translation. Integration code and encrypted-token support are optional; setup, security requirements, and current limitations are documented in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md). Provider API operations—including publishing, file transfer, translation, and dubbing—are not implemented yet.

## Processing pipeline

1. FFprobe reads the video's duration and dimensions.
2. faster-whisper transcribes speech and returns word-level timestamps.
3. Candidate windows are built around transcript boundaries and bounded by the requested clip duration.
4. A transparent scoring heuristic ranks each candidate.
5. FFmpeg cuts, center-crops, optionally burns in subtitles, and exports H.264/AAC MP4 files.

If faster-whisper is unavailable, ShortForge falls back to evenly spaced time windows without captions. This fallback is useful for testing the video pipeline, but it is not semantic AI selection.

## API

- `GET /api/health` — health check.
- `GET /api/integrations` — list supported integration adapters and connection status.
- `POST /api/integrations/{provider}/authorize` — start an OAuth connection.
- `GET /api/integrations/oauth/callback` — OAuth callback; stores encrypted tokens.
- `DELETE /api/integrations/{provider}` — remove a locally stored connection.
- `POST /api/jobs` — multipart upload; fields: `file`, `clip_count`, `min_seconds`, `max_seconds`, `aspect_ratio`, `prompt`, `language`.
- `GET /api/jobs` — jobs held by the current process.
- `GET /api/jobs/{id}` — project status and generated clip metadata.
- `GET /api/jobs/{id}/timeline.fcpxml` — export selected source segments as an FCPXML timeline.
- `DELETE /api/jobs/{id}` — delete a project and its files.
- `GET /files/{job_id}/{filename}` — generated MP4 download.
- `GET /subtitles/{job_id}/{filename}` — generated SRT download.

## Current limitations

This is an early-stage product, not feature parity with a commercial editing platform. The current editor supports trim-range changes, title overlays, caption placement/size and custom text, aspect ratio, optional logo overlays, background music beds, and timed user-supplied B-roll overlays. FCPXML export is a basic interchange timeline and should be checked on copies of projects before production use. OpenCV face-aware anchoring samples a few frames and chooses a stable face-centered crop per clip. It is not continuous tracking, multiple-speaker detection, or automatic shot-by-shot reframing.

Projects and job results are persisted in SQLite and interrupted jobs are re-queued after restart. The app is single-user and does not provide team workspaces or per-user data isolation. For a server deployment, set a long random `SHORTFORGE_API_KEY`; the browser login stores it in an HttpOnly cookie. Set `SHORTFORGE_COOKIE_SECURE=true` when serving through HTTPS. The Docker Compose port is bound to localhost by default. Do not expose this service over plain HTTP or share one API key among untrusted users.

## Roadmap

1. Continuous subject tracking across frames, multiple speakers, and shot-aware reframing (current face anchoring is sampled/static).
2. Full multitrack timeline with per-word caption editing, animations, transitions, brand kits, and reusable presets.
3. AI-generated B-roll, semantic scene/audio analysis, and model-backed highlight ranking.
4. Multi-user accounts, team workspaces, roles, quotas, database migrations, Redis-backed job workers, and object storage.
5. Provider API operations for the optional OAuth integration foundation.
6. OAuth-capable voice-dubbing provider selection, translation, and NLE interchange formats (Premiere/Resolve).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/CONTRIBUTING_TESTS.md](docs/CONTRIBUTING_TESTS.md), and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Use the GitHub bug and feature templates so reports include reproducible details without sharing private footage.

Current implemented behavior and remaining work are tracked in [docs/DEVELOPMENT_STATUS.md](docs/DEVELOPMENT_STATUS.md).

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
```

## License

MIT. See [LICENSE](LICENSE). Third-party dependencies retain their own licenses. Users are responsible for having the rights and permissions needed to process and publish source videos.
