# Development status

ShortForge is an actively developed, local-first MVP. This file distinguishes implemented behavior from work that remains open.

## Implemented

- Local upload with file-size and extension checks.
- faster-whisper transcription with word timestamps.
- Transcript-window selection and explainable heuristic scoring.
- Optional audio-energy bonus before top-N selection.
- FFmpeg exports in 9:16, 4:5, 1:1 and 16:9.
- SRT captions, editable replacement caption text, title overlays and trim ranges.
- Optional logo overlays, background music mixed under source audio, and timed user-supplied B-roll.
- Optional OpenCV sampled face anchor (per-clip stable crop, not continuous tracking).
- SQLite project persistence and re-queueing interrupted jobs after restart.
- Optional single-admin API key protection.
- Basic FCPXML source-timeline export.
- GitHub Actions: Python tests, FFmpeg integration test, frontend JavaScript syntax check, Docker build.

## In progress / not production-complete

- Continuous face/person tracking, active-speaker identification, and shot-aware reframing.
- Full multitrack timeline, word-by-word caption editor, transitions, animations and reusable brand kits.
- AI-generated B-roll and model-backed visual/audio scene understanding.
- Real multilingual translation, TTS dubbing, voice alignment and lip-sync.
- Official OAuth integrations for scheduling and publishing to social platforms.
- Multi-user accounts, teams, workspace roles, quotas and tenant-level isolation.
- Redis-backed distributed workers and S3-compatible object storage.
- Import/export validation in specific versions of Premiere Pro, Final Cut Pro and DaVinci Resolve.

## Validation notes

CI can validate synthetic media renders and code-level behavior. It cannot prove highlight quality, face tracking quality, captions accuracy, or performance across every user device and video type. Real-world sample testing is still needed. Do not use private or unlicensed source media for testing.
