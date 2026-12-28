from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

from .scoring import Word, rank_windows, words_to_windows

_MODEL = None
_MODEL_LOCK = threading.Lock()


def _run(command: list[str], *, cwd: Path | None = None) -> str:
    completed = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "Unknown media tool error")[-1800:]
        raise RuntimeError(f"Media processing failed: {detail}")
    return completed.stdout


def probe_video(source: Path) -> tuple[float, int, int]:
    raw = _run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=width,height,codec_type",
        "-of", "json", str(source),
    ])
    payload = json.loads(raw)
    duration = float(payload.get("format", {}).get("duration", 0) or 0)
    video = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
        None,
    )
    if not video or duration <= 0:
        raise RuntimeError("The uploaded file does not contain a readable video stream.")
    return duration, int(video.get("width", 0)), int(video.get("height", 0))


def transcribe(source: Path, language: str) -> tuple[list[Word], str]:
    """Run local Whisper. The model is loaded once and cached by CTranslate2."""
    global _MODEL
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return [], ""

    with _MODEL_LOCK:
        if _MODEL is None:
            model_name = os.getenv("WHISPER_MODEL", "small")
            device = os.getenv("WHISPER_DEVICE", "cpu")
            compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
            _MODEL = WhisperModel(model_name, device=device, compute_type=compute_type)

    lang = None if language == "auto" else language
    segments, _info = _MODEL.transcribe(
        str(source), language=lang, word_timestamps=True, vad_filter=True
    )
    words: list[Word] = []
    transcript_parts: list[str] = []
    for segment in segments:
        transcript_parts.append(segment.text.strip())
        if segment.words:
            for word in segment.words:
                if word.start is not None and word.end is not None:
                    words.append(Word(float(word.start), float(word.end), word.word.strip()))
    return words, " ".join(transcript_parts).strip()


def _fallback_windows(
    duration: float, min_seconds: int, max_seconds: int, limit: int
) -> list[dict[str, Any]]:
    span = min(max_seconds, max(min_seconds, 32))
    if duration <= span:
        return [{
            "start": 0.0, "end": duration, "text": "Video highlight", "score": 52,
            "reason": "Fallback time window (transcription unavailable)",
        }]
    # Without speech recognition, spread windows across the full source.
    count = max(1, min(limit, int((duration - min_seconds) // max(1, span - 1)) + 1))
    if count == 1:
        starts = [(duration - span) / 2]
    else:
        latest_start = max(0.0, duration - span)
        starts = [latest_start * index / (count - 1) for index in range(count)]
    return [
        {
            "start": start, "end": min(duration, start + span), "text": "Video highlight",
            "score": 50, "reason": "Fallback time window (transcription unavailable)",
        }
        for start in starts
    ]


def _srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def write_srt(words: list[Word], start: float, end: float, destination: Path) -> None:
    visible = [word for word in words if word.end > start and word.start < end]
    lines: list[str] = []
    group: list[Word] = []

    def append_group(items: list[Word]) -> None:
        first, last = items[0], items[-1]
        local_start = max(0.0, first.start - start)
        local_end = max(local_start + 0.15, min(end - start, last.end - start))
        cue_number = len([line for line in lines if line == ""]) + 1
        lines.extend([
            str(cue_number),
            f"{_srt_time(local_start)} --> {_srt_time(local_end)}",
            " ".join(item.text for item in items).strip(),
            "",
        ])

    for word in visible:
        group.append(word)
        text = " ".join(item.text for item in group).strip()
        if len(group) >= 5 or len(text) >= 34 or word.text.endswith((".", "?", "!")):
            append_group(group)
            group = []
    if group:
        append_group(group)
    destination.write_text("\n".join(lines), encoding="utf-8")


def _video_filter(aspect_ratio: str, subtitle_file: str | None) -> str:
    sizes = {
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
        "16:9": (1920, 1080),
    }
    width, height = sizes[aspect_ratio]
    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        "setsar=1",
    ]
    if subtitle_file:
        filters.append(
            f"subtitles={subtitle_file}:force_style='FontName=Arial,FontSize=18,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=1,"
            "Outline=2,Shadow=1,Alignment=2,MarginV=90'"
        )
    return ",".join(filters)


def process_video(
    source_path: Path, job_id: str, output_dir: Path, options: dict[str, Any]
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    duration, width, height = probe_video(source_path)
    words, transcript = transcribe(source_path, options.get("language", "auto"))

    if words:
        candidates = words_to_windows(
            words,
            duration=duration,
            min_seconds=options["min_seconds"],
            max_seconds=options["max_seconds"],
            prompt=options.get("prompt", ""),
        )
        candidates = rank_windows(candidates, limit=options["clip_count"])
    else:
        candidates = _fallback_windows(
            duration, options["min_seconds"], options["max_seconds"], options["clip_count"]
        )

    if not candidates:
        raise RuntimeError(
            "No suitable clips were found. Try a shorter minimum clip length or another video."
        )

    results: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates, start=1):
        clip_name = f"clip_{index:02}.mp4"
        subtitle_name = f"clip_{index:02}.srt"
        subtitle_path = output_dir / subtitle_name
        has_subtitles = bool(words)
        if has_subtitles:
            write_srt(words, candidate["start"], candidate["end"], subtitle_path)

        video_filter = _video_filter(
            options["aspect_ratio"], subtitle_name if has_subtitles else None
        )
        command = [
            "ffmpeg", "-y", "-ss", f"{candidate['start']:.3f}", "-i", str(source_path),
            "-t", f"{candidate['end'] - candidate['start']:.3f}", "-vf", video_filter,
            "-c:v", "libx264", "-preset", os.getenv("FFMPEG_PRESET", "veryfast"),
            "-crf", os.getenv("FFMPEG_CRF", "22"), "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", clip_name,
        ]
        _run(command, cwd=output_dir)
        results.append({
            "id": f"{job_id}-{index}",
            "filename": clip_name,
            "url": f"/files/{job_id}/{clip_name}",
            "subtitle_url": f"/subtitles/{job_id}/{subtitle_name}" if has_subtitles else None,
            "start": round(candidate["start"], 2),
            "end": round(candidate["end"], 2),
            "duration": round(candidate["end"] - candidate["start"], 2),
            "score": candidate["score"],
            "title": candidate.get("title") or candidate.get("text", "Highlight")[:72],
            "reason": candidate.get("reason", "Strong transcript signals"),
        })
    return {
        "duration": round(duration, 2),
        "width": width,
        "height": height,
        "transcript": transcript,
        "clips": results,
    }
