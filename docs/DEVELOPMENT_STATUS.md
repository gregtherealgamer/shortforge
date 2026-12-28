# Development status

ShortForge is an actively developed, local-first MVP. This file distinguishes implemented behavior from work that remains open.

## Implemented

- Local upload with file-size and extension checks.
- faster-whisper transcription with word timestamps.
- Sentence-aligned highlight selection with explainable text-signal score breakdowns and configurable weights.
- Duplicate suppression by overlap and transcript similarity; short speech-centered boundary padding.
- FFmpeg scene-change analysis, audio energy/emphasis cues, and optional local semantic, emotion, and speaker models.
- FFmpeg exports in 9:16, 4:5, 1:1 and 16:9.
- SRT captions, editable replacement caption text, title overlays and trim ranges.
- Optional logo overlays, background music mixed under source audio, and timed user-supplied B-roll.
- Optional OpenCV sampled face anchor (per-clip stable crop, not continuous tracking).
- SQLite project persistence and re-queueing interrupted jobs after restart.
- Optional single-admin API key protection.
- Basic FCPXML source-timeline export.
- GitHub Actions: Python tests, FFmpeg integration test, frontend JavaScript syntax check, Docker build.

## In progress / not production-complete

- Continuous face/person tracking, speaker-conditioned editing, and shot-aware reframing.
- Full multitrack timeline, word-by-word caption editor, transitions, animations and reusable brand kits.
- AI-generated B-roll and deeper visual/audio scene understanding beyond cut detection and optional model signals.
- Real multilingual translation, TTS dubbing, voice alignment and lip-sync.
- Official OAuth integrations for scheduling and publishing to social platforms.
- Multi-user accounts, teams, workspace roles, quotas and tenant-level isolation.
- Redis-backed distributed workers and S3-compatible object storage.
- Import/export validation in specific versions of Premiere Pro, Final Cut Pro and DaVinci Resolve.

## Validation notes

CI can validate synthetic media renders and code-level behavior. The synthetic scene benchmark is automated. Quality benchmarking on licensed footage remains opt-in because redistributing source media is not appropriate: use a licensed local sample and human-labeled highlight ranges for project-specific evaluation. CI cannot prove highlight quality, captions accuracy, or performance across every device and video type. Do not use private or unlicensed source media for testing.
