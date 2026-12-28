# Testing and reporting issues

## Before opening an issue

Include the ShortForge commit SHA, operating system, Python/Docker version, Whisper model, and FFmpeg version. Describe the exact settings and steps to reproduce. Remove API keys, usernames, local paths and all personal or sensitive information from logs.

Do not upload private video or audio to a public issue. A short synthetic reproduction or a description is preferred.

## Local checks

```bash
pip install -r requirements-dev.txt
pytest -q
```

Install FFmpeg and FFprobe first. To enable optional CPU face/person tracking locally:

```bash
pip install -r requirements-reframe.txt
```

## High-value test areas

- Fresh Docker and Python installs on Windows, macOS and Linux.
- Videos with and without audio; variable frame rate, rotation metadata and non-16:9 dimensions.
- Quiet speech, multiple speakers, music-only and noisy recordings.
- Long uploads, interrupted processing, storage cleanup and server restart recovery.
- B-roll and logo inputs with unusual aspect ratios.
- Correct crop, subtitles and audio sync in exported MP4 files.
- Dynamic crop interpolation and centered fallback when optional OpenCV is missing or detects no subjects.

Please do not include real creator media in automated tests. Use generated/synthetic test patterns wherever possible.
