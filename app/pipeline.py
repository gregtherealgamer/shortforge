from __future__ import annotations

import json
import os
import statistics
import subprocess
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from .scoring import Word, rank_windows, words_to_windows

_MODEL = None
_MODEL_LOCK = threading.Lock()
Progress = Callable[[int, str], None]


def _notify(callback: Progress | None, value: int, message: str) -> None:
    if callback:
        callback(value, message)


def _run(command: list[str], *, cwd: Path | None = None, timeout: int = 60 * 60) -> str:
    try:
        completed = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
    except FileNotFoundError as exc:
        binary = command[0]
        raise RuntimeError(f"Required program '{binary}' was not found. Install FFmpeg and FFprobe.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Media command exceeded the {timeout}-second processing limit.") from exc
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



def probe_audio(source: Path) -> None:
    raw = _run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_type", "-of", "json", str(source),
    ])
    if not json.loads(raw).get("streams"):
        raise RuntimeError("The uploaded file does not contain a readable audio stream.")


def _audio_energy_by_second(source: Path) -> list[float]:
    """Return one RMS energy sample per second using a low-bitrate mono FFmpeg decode."""
    import array
    import math
    import sys

    completed = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(source), "-vn", "-ac", "1",
         "-ar", "4000", "-f", "s16le", "pipe:1"],
        capture_output=True,
        timeout=60 * 30,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace")[-800:]
        raise RuntimeError(f"Could not analyze source audio: {detail}")
    samples = array.array("h")
    samples.frombytes(completed.stdout[: len(completed.stdout) - (len(completed.stdout) % 2)])
    if sys.byteorder != "little":
        samples.byteswap()
    per_second = 4000
    energies: list[float] = []
    for offset in range(0, len(samples), per_second):
        chunk = samples[offset:offset + per_second]
        if not chunk:
            continue
        mean_square = sum(sample * sample for sample in chunk) / len(chunk)
        energies.append(math.sqrt(mean_square))
    return energies


def _apply_audio_energy(
    candidates: list[dict[str, Any]], energy_by_second: list[float]
) -> None:
    """Add a small relative RMS bonus; never replace the transcript ranking."""
    if not candidates or not energy_by_second:
        return
    import math

    values: list[float] = []
    for candidate in candidates:
        first = max(0, int(candidate["start"]))
        last = max(first + 1, math.ceil(candidate["end"]))
        samples = energy_by_second[first:last]
        value = sum(samples) / len(samples) if samples else 0.0
        candidate["audio_energy"] = round(value, 2)
        values.append(value)
    baseline = statistics.median(values)
    peak = max(values)
    spread = peak - baseline
    if spread <= 1e-6:
        return
    for candidate, value in zip(candidates, values):
        bonus = round(6 * max(0.0, min(1.0, (value - baseline) / spread)))
        candidate["audio_energy_bonus"] = bonus
        if bonus:
            candidate["score"] = min(99, int(candidate["score"]) + bonus)
            candidate["reason"] = candidate.get("reason", "").rstrip() + ", elevated audio energy"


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
    latest_start = max(0.0, duration - span)
    # Spread samples across the full timeline, preferring the requested count.
    count = max(1, min(limit, int(duration // max(min_seconds, 1))))
    starts = [latest_start * index / max(1, count - 1) for index in range(count)]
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


def write_srt(
    words: list[Word] | list[dict[str, Any]],
    start: float,
    end: float,
    destination: Path,
) -> None:
    normalized = [
        item if isinstance(item, Word) else Word(
            float(item["start"]), float(item["end"]), str(item["text"])
        )
        for item in words
    ]
    visible = [word for word in normalized if word.end > start and word.start < end]
    lines: list[str] = []
    group: list[Word] = []

    def append_group(items: list[Word]) -> None:
        first, last = items[0], items[-1]
        local_start = max(0.0, first.start - start)
        local_end = max(local_start + 0.15, min(end - start, last.end - start))
        cue_number = (len(lines) // 4) + 1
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
    destination.write_text("\n".join(lines).rstrip() + ("\n" if lines else ""), encoding="utf-8")


def _face_center(source: Path, start: float, end: float) -> tuple[float, float] | None:
    """Estimate a stable face anchor from sparse frames; optional OpenCV dependency."""
    try:
        import cv2  # type: ignore
    except ImportError:
        return None
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        return None
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(str(cascade_path))
    centers_x: list[float] = []
    centers_y: list[float] = []
    try:
        for timestamp in [start + (end - start) * fraction for fraction in (0.15, 0.3, 0.5, 0.7, 0.85)]:
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = capture.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=5, minSize=(36, 36)
            )
            if len(faces):
                x, y, width, height = max(faces, key=lambda item: item[2] * item[3])
                centers_x.append(float(x + width / 2))
                centers_y.append(float(y + height / 2))
    finally:
        capture.release()
    if not centers_x:
        return None
    return statistics.median(centers_x), statistics.median(centers_y)


def _crop_filter(
    source: Path,
    start: float,
    end: float,
    source_width: int,
    source_height: int,
    aspect_ratio: str,
    face_aware: bool = True,
) -> str:
    sizes = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
    output_width, output_height = sizes[aspect_ratio]
    target = output_width / output_height
    source_ratio = source_width / max(1, source_height)
    anchor = _face_center(source, start, end) if face_aware else None
    if source_ratio >= target:
        crop_height = source_height - (source_height % 2)
        crop_width = int(crop_height * target) - (int(crop_height * target) % 2)
        center_x = anchor[0] if anchor else source_width / 2
        crop_x = max(0, min(source_width - crop_width, int(center_x - crop_width / 2)))
        crop_y = 0
    else:
        crop_width = source_width - (source_width % 2)
        crop_height = int(crop_width / target) - (int(crop_width / target) % 2)
        center_y = anchor[1] if anchor else source_height / 2
        crop_y = max(0, min(source_height - crop_height, int(center_y - crop_height / 2)))
        crop_x = 0
    return f"crop={crop_width}:{crop_height}:{crop_x}:{crop_y},scale={output_width}:{output_height},setsar=1"


def _escape_filter_path(path: str) -> str:
    # Filter arguments need their own escaping layer (FFmpeg filtergraph syntax).
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")


def write_word_ass(
    words: list[Word] | list[dict[str, Any]],
    start: float,
    end: float,
    destination: Path,
    style: str = "classic",
    animation: str = "none",
    position: str = "bottom",
    font_size: int = 64,
) -> None:
    """Write one timed ASS event per word so word edits and styling survive render."""
    styles = {
        "classic": ("&H00FFFFFF", "&H80000000", 1, 2, 0),
        "bold": ("&H0000FFFF", "&H80000000", 1, 3, -1),
        "boxed": ("&H00FFFFFF", "&H80000000", 3, 2, -1),
    }
    if style not in styles or animation not in {"none", "fade", "pop"}:
        raise ValueError("Unsupported caption style or animation.")
    primary, outline, border_style, outline_width, bold = styles[style]
    normalized = [
        item if isinstance(item, Word) else Word(
            float(item["start"]), float(item["end"]), str(item["text"])
        )
        for item in words
    ]
    alignment = {"bottom": 2, "middle": 5, "top": 8}[position]
    margin_v = 150 if position == "bottom" else 60
    if animation == "fade":
        anim_tag = r"\fad(100,100)"
    elif animation == "pop":
        anim_tag = r"\fscx80\fscy80\t(0,100,\fscx100\fscy100)"
    else:
        anim_tag = ""

    def ass_time(seconds: float) -> str:
        centiseconds = max(0, int(seconds * 100))
        hours, remainder = divmod(centiseconds, 360000)
        minutes, remainder = divmod(remainder, 6000)
        whole_seconds, fraction = divmod(remainder, 100)
        return f"{hours}:{minutes:02}:{whole_seconds:02}.{fraction:02}"

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Word,Arial,{font_size},{primary},&H000000FF,{outline},&H80000000,{bold},0,0,0,100,100,0,0,"
        f"{border_style},{outline_width},1,{alignment},60,60,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for word in normalized:
        if word.end <= start or word.start >= end or not word.text.strip():
            continue
        local_start = max(0.0, word.start - start)
        local_end = min(end - start, word.end - start)
        safe_text = (
            word.text.replace("\r", " ").replace("\n", " ")
            .replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
        )
        override = f"{{{anim_tag}}}" if anim_tag else ""
        lines.append(
            f"Dialogue: 0,{ass_time(local_start)},{ass_time(local_end)},Word,,0,0,0,,"
            f"{override}{safe_text}"
        )
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _render_command(
    source_path: Path,
    output_path: Path,
    start: float,
    end: float,
    aspect_ratio: str,
    source_width: int,
    source_height: int,
    subtitle_path: Path | None,
    caption_position: str,
    caption_font_size: int,
    title: str,
    face_aware: bool = True,
    logo_path: Path | None = None,
    music_path: Path | None = None,
    music_volume: float = 0.18,
    broll_path: Path | None = None,
    broll_start: float = 0.0,
    broll_end: float | None = None,
    source_volume: float = 1.0,
    logo_position: str = "bottom-right",
    broll_position: str = "full-frame",
    text_overlay: str = "",
    text_overlay_start: float = 0.0,
    text_overlay_end: float | None = None,
    transition: str = "none",
) -> list[str]:
    output_dir = output_path.parent
    filters = [
        _crop_filter(
            source_path, start, end, source_width, source_height, aspect_ratio, face_aware
        )
    ]
    if subtitle_path:
        alignment = {"bottom": 2, "middle": 5, "top": 8}[caption_position]
        margin = 85 if caption_position == "bottom" else 40
        if subtitle_path.suffix.lower() == ".ass":
            subtitle_filter = (
                f"subtitles={_escape_filter_path(subtitle_path.name)}:"
                f"force_style='FontSize={caption_font_size},Alignment={alignment},MarginV={margin}'"
            )
        else:
            subtitle_filter = (
                f"subtitles={_escape_filter_path(subtitle_path.name)}:"
                f"force_style='FontName=Arial,FontSize={caption_font_size},"
                f"PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=1,"
                f"Outline=2,Shadow=1,Alignment={alignment},MarginV={margin}'"
            )
        filters.append(subtitle_filter)
    if title.strip():
        title_file = output_dir / (output_path.stem + "_title.txt")
        title_file.write_text(title.strip().replace(chr(13), " ").replace(chr(10), " "), encoding="utf-8")
        filters.append(
            f"drawtext=textfile={_escape_filter_path(title_file.name)}:"
            "expansion=none:fontcolor=white:fontsize=54:box=1:boxcolor=black@0.55:"
            "boxborderw=18:x=(w-text_w)/2:y=70"
        )
    if text_overlay.strip():
        overlay_file = output_dir / (output_path.stem + "_overlay.txt")
        overlay_file.write_text(
            text_overlay.strip().replace(chr(13), " ").replace(chr(10), " "),
            encoding="utf-8",
        )
        overlay_start = max(0.0, text_overlay_start)
        overlay_end = min(end - start, text_overlay_end if text_overlay_end is not None else end - start)
        filters.append(
            f"drawtext=textfile={_escape_filter_path(overlay_file.name)}:"
            "expansion=none:fontcolor=white:fontsize=44:box=1:boxcolor=black@0.55:boxborderw=14:"
            "x=(w-text_w)/2:y=h*0.68:"
            f"enable='between(t,{overlay_start:.3f},{overlay_end:.3f})'"
        )

    command = ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", str(source_path)]
    logo_index = None
    music_index = None
    broll_index = None
    next_input = 1
    if logo_path:
        logo_index = next_input
        next_input += 1
        command.extend(["-loop", "1", "-i", str(logo_path)])
    if music_path:
        music_index = next_input
        next_input += 1
        command.extend(["-stream_loop", "-1", "-i", str(music_path)])
    if broll_path:
        broll_index = next_input
        command.extend(["-stream_loop", "-1", "-i", str(broll_path)])
    command.extend(["-t", f"{end - start:.3f}"])

    complex_parts: list[str] = []
    needs_video_graph = bool(logo_path or broll_path or music_path)
    fade_filter = None
    if transition == "fade":
        fade_duration = min(1.0, (end - start) / 3)
        fade_filter = f"fade=t=out:st={end - start - fade_duration:.3f}:d={fade_duration:.3f}"
        if not needs_video_graph:
            filters.append(fade_filter)
    if needs_video_graph:
        complex_parts.append(f"[0:v]{','.join(filters)}[base]")
        current_video = "base"
        if logo_path:
            complex_parts.append(f"[{logo_index}:v]scale=220:-1[logo]")
            next_video = "withlogo" if broll_path else "vout"
            positions = {
                "top-left": "36:36",
                "top-right": "W-w-36:36",
                "bottom-left": "36:H-h-36",
                "bottom-right": "W-w-36:H-h-36",
            }
            complex_parts.append(
                f"[{current_video}][logo]overlay={positions[logo_position]}:shortest=1[{next_video}]"
            )
            current_video = next_video
        if broll_path:
            dimensions = {
                "9:16": (1080, 1920), "4:5": (1080, 1350),
                "1:1": (1080, 1080), "16:9": (1920, 1080),
            }
            out_width, out_height = dimensions[aspect_ratio]
            if broll_position == "full-frame":
                broll_filter = (
                    f"scale={out_width}:{out_height}:"
                    f"force_original_aspect_ratio=increase,crop={out_width}:{out_height}"
                )
                broll_xy = "0:0"
            else:
                broll_width = out_width // 3
                broll_height = out_height // 3
                broll_filter = (
                    f"scale={broll_width}:{broll_height}:"
                    "force_original_aspect_ratio=decrease"
                )
                broll_xy = {
                    "top-left": "36:36",
                    "top-right": "W-w-36:36",
                    "bottom-left": "36:H-h-36",
                    "bottom-right": "W-w-36:H-h-36",
                }[broll_position]
            complex_parts.append(f"[{broll_index}:v]{broll_filter}[broll]")
            local_start = max(0.0, broll_start)
            local_end = min(end - start, broll_end if broll_end is not None else end - start)
            complex_parts.append(
                f"[{current_video}][broll]overlay={broll_xy}:"
                f"enable='between(t,{local_start:.3f},{local_end:.3f})':shortest=1[vout]"
            )
        elif not logo_path:
            complex_parts.append("[base]null[vout]")
        if fade_filter:
            complex_parts.append(f"[vout]{fade_filter}[vfinal]")

    if music_path:
        # Keep original speech when present; mix a quieter music bed underneath.
        probe = _run([
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_type", "-of", "json", str(source_path),
        ])
        has_source_audio = bool(json.loads(probe).get("streams"))
        if has_source_audio:
            complex_parts.append(f"[0:a:0]volume={source_volume:.3f}[original_audio]")
            complex_parts.append(
                f"[{music_index}:a:0]volume={max(0.0, min(1.0, music_volume)):.3f},"
                f"atrim=duration={end - start:.3f}[background_audio]"
            )
            complex_parts.append(
                "[original_audio][background_audio]amix=inputs=2:duration=first:"
                "dropout_transition=2[aout]"
            )
        else:
            complex_parts.append(
                f"[{music_index}:a:0]volume={max(0.0, min(1.0, music_volume)):.3f},"
                f"atrim=duration={end - start:.3f}[aout]"
            )

    if needs_video_graph:
        command.extend([
            "-filter_complex", ";".join(complex_parts),
            "-map", "[vfinal]" if transition == "fade" else "[vout]",
        ])
        command.extend(["-map", "[aout]"] if music_path else ["-map", "0:a?"])
    else:
        command.extend(["-vf", ",".join(filters), "-map", "0:v:0", "-map", "0:a?"])
    if not music_path and source_volume != 1.0:
        command.extend(["-af", f"volume={source_volume:.3f}"])

    command.extend([
        "-c:v", "libx264",
        "-preset", os.getenv("FFMPEG_PRESET", "veryfast"),
        "-crf", os.getenv("FFMPEG_CRF", "22"),
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        str(output_path.name),
    ])
    return command


def write_custom_srt(text: str, duration: float, destination: Path) -> None:
    clean = text.replace("-->", "→").strip()
    if not clean:
        destination.write_text("", encoding="utf-8")
        return
    destination.write_text(
        f"1\n00:00:00,000 --> {_srt_time(duration)}\n{clean}\n",
        encoding="utf-8",
    )


def render_clip(
    source_path: Path,
    output_path: Path,
    start: float,
    end: float,
    aspect_ratio: str,
    words: list[Word] | list[dict[str, Any]],
    burn_captions: bool = True,
    caption_position: str = "bottom",
    caption_font_size: int = 18,
    title: str = "",
    face_aware: bool = True,
    logo_path: Path | None = None,
    music_path: Path | None = None,
    music_volume: float = 0.18,
    broll_path: Path | None = None,
    broll_start: float = 0.0,
    broll_end: float | None = None,
    caption_text: str = "",
    caption_words: list[dict[str, Any]] | None = None,
    caption_style: str = "classic",
    caption_animation: str = "none",
    source_volume: float = 1.0,
    logo_position: str = "bottom-right",
    broll_position: str = "full-frame",
    text_overlay: str = "",
    text_overlay_start: float = 0.0,
    text_overlay_end: float | None = None,
    transition: str = "none",
) -> dict[str, Any]:
    if not source_path.is_file():
        raise RuntimeError("The original source video is missing.")
    duration, source_width, source_height = probe_video(source_path)
    if start < 0 or end <= start or end > duration + 0.1:
        raise ValueError("Clip time range is outside the source video.")
    if broll_start < 0 or (broll_end is not None and broll_end <= broll_start):
        raise ValueError("B-roll start/end range is invalid.")
    if broll_end is not None and broll_end > end - start:
        raise ValueError("B-roll range must fit within the edited clip duration.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    subtitle_path = None
    subtitle_url = None
    if burn_captions and (caption_text.strip() or words or caption_words is not None):
        if caption_words is not None and not caption_text.strip():
            subtitle_path = output_path.with_suffix(".ass")
            write_word_ass(
                caption_words, start, end, subtitle_path,
                style=caption_style, animation=caption_animation,
                position=caption_position, font_size=caption_font_size,
            )
            srt_path = output_path.with_suffix(".srt")
            write_srt(caption_words, start, end, srt_path)
            subtitle_url = f"/subtitles/{output_path.parent.name}/{srt_path.name}"
        elif caption_text.strip():
            subtitle_path = output_path.with_suffix(".srt")
            write_custom_srt(caption_text, end - start, subtitle_path)
        else:
            subtitle_path = output_path.with_suffix(".srt")
            write_srt(words, start, end, subtitle_path)
        if subtitle_path.suffix == ".srt":
            subtitle_url = f"/subtitles/{output_path.parent.name}/{subtitle_path.name}"

    command = _render_command(
        source_path, output_path, start, end, aspect_ratio,
        source_width, source_height,
        subtitle_path if subtitle_path and subtitle_path.stat().st_size else None,
        caption_position, caption_font_size, title, face_aware,
        logo_path=logo_path, music_path=music_path, music_volume=music_volume,
        broll_path=broll_path, broll_start=broll_start, broll_end=broll_end,
        source_volume=source_volume, logo_position=logo_position,
        broll_position=broll_position, text_overlay=text_overlay,
        text_overlay_start=text_overlay_start, text_overlay_end=text_overlay_end,
        transition=transition,
    )
    _run(command, cwd=output_path.parent)
    return {
        "url": f"/files/{output_path.parent.name}/{output_path.name}",
        "subtitle_url": subtitle_url,
        "start": round(start, 2),
        "end": round(end, 2),
        "duration": round(end - start, 2),
    }


def process_video(
    source_path: Path,
    job_id: str,
    output_dir: Path,
    options: dict[str, Any],
    progress_callback: Progress | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    _notify(progress_callback, 5, "Inspecting source video…")
    duration, width, height = probe_video(source_path)
    _notify(progress_callback, 12, "Loading local speech recognition model…")
    words, transcript = transcribe(source_path, options.get("language", "auto"))
    _notify(progress_callback, 48, "Finding and ranking highlight moments…")

    if words:
        candidates = words_to_windows(
            words, duration=duration,
            min_seconds=options["min_seconds"], max_seconds=options["max_seconds"],
            prompt=options.get("prompt", ""),
        )
    else:
        candidates = _fallback_windows(
            duration, options["min_seconds"], options["max_seconds"], options["clip_count"]
        )
    try:
        _apply_audio_energy(candidates, _audio_energy_by_second(source_path))
    except Exception:
        # Audio analysis is an optional ranking signal; it must not block video exports.
        pass
    if words:
        candidates = rank_windows(candidates, limit=options["clip_count"])
    if not candidates:
        raise RuntimeError(
            "No suitable clips were found. Try shorter clip lengths or a video with more speech."
        )

    results: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates, start=1):
        clip_name = f"clip_{index:02}.mp4"
        output_path = output_dir / clip_name
        subtitle_path = output_dir / f"clip_{index:02}.srt"
        if words:
            write_srt(words, candidate["start"], candidate["end"], subtitle_path)
        command = _render_command(
            source_path, output_path, candidate["start"], candidate["end"],
            options["aspect_ratio"], width, height,
            subtitle_path if words and subtitle_path.stat().st_size else None,
            "bottom", 18, "", True,
        )
        _run(command, cwd=output_dir, timeout=60 * 60)
        results.append({
            "id": f"{job_id}-{index}",
            "filename": clip_name,
            "url": f"/files/{job_id}/{clip_name}",
            "subtitle_url": f"/subtitles/{job_id}/{subtitle_path.name}" if words else None,
            "start": round(candidate["start"], 2),
            "end": round(candidate["end"], 2),
            "duration": round(candidate["end"] - candidate["start"], 2),
            "score": candidate["score"],
            "title": candidate.get("title") or candidate.get("text", "Highlight")[:72],
            "reason": candidate.get("reason", "Strong transcript signals"),
        })
        pct = 55 + int(42 * index / len(candidates))
        _notify(progress_callback, pct, f"Rendering clip {index} of {len(candidates)}…")
    return {
        "duration": round(duration, 2),
        "width": width,
        "height": height,
        "transcript": transcript,
        "transcript_words": [asdict(word) for word in words],
        "clips": results,
    }
