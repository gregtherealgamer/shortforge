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


def _smooth_track(
    points: list[tuple[float, float, float]],
    source_width: int,
    source_height: int,
    alpha: float = 0.35,
) -> list[tuple[float, float, float]]:
    if not points:
        return []
    smoothed = [points[0]]
    for timestamp, x, y in points[1:]:
        _, previous_x, previous_y = smoothed[-1]
        smoothed.append((
            timestamp,
            max(0.0, min(source_width, previous_x + alpha * (x - previous_x))),
            max(0.0, min(source_height, previous_y + alpha * (y - previous_y))),
        ))
    return smoothed


def _select_subject_center(
    visible: list[int],
    positions: dict[int, tuple[float, float]],
    tracks: dict[int, dict[str, Any]],
    active_track: int | None,
    crop_width: int,
    crop_height: int,
) -> tuple[float, float]:
    centers = [positions[track_id] for track_id in visible]
    xs = [center[0] for center in centers]
    ys = [center[1] for center in centers]
    fits_crop = (
        max(xs) - min(xs) <= crop_width * 0.8
        and max(ys) - min(ys) <= crop_height * 0.8
    )
    if fits_crop:
        return sum(xs) / len(xs), sum(ys) / len(ys)
    selected = active_track if active_track in visible else max(
        visible, key=lambda track_id: tracks[track_id]["area"]
    )
    return positions[selected]


def _track_subjects(
    source: Path,
    start: float,
    end: float,
    source_width: int,
    source_height: int,
    crop_width: int,
    crop_height: int,
    audio_energy_by_second: list[float] | None = None,
) -> list[tuple[float, float, float]]:
    """Track faces and people at low resolution, returning clip-relative subject centers."""
    try:
        import cv2  # type: ignore
        import numpy as np
    except ImportError:
        return []

    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        capture.release()
        return []

    cascade = cv2.CascadeClassifier(
        str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    )
    if cascade.empty():
        capture.release()
        return []

    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    max_width = 480
    scale = min(1.0, max_width / max(1, source_width))
    sample_interval = 0.5
    sample_count = max(1, int((end - start) / sample_interval) + 1)
    sample_times = [min(end, start + index * sample_interval) for index in range(sample_count)]
    if sample_times[-1] < end:
        sample_times.append(end)
    tracks: dict[int, dict[str, Any]] = {}
    next_track_id = 0
    previous_gray = None
    frame_positions: list[dict[int, tuple[float, float]]] = []

    try:
        for sample_index, timestamp in enumerate(sample_times):
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = capture.read()
            if not ok:
                frame_positions.append({})
                continue
            if scale < 1:
                frame = cv2.resize(frame, (round(source_width * scale), round(source_height * scale)))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = [
                (int(x), int(y), int(w), int(h), "face")
                for x, y, w, h in cascade.detectMultiScale(
                    gray, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24)
                )
            ]
            people: list[tuple[int, int, int, int, str]] = []
            if sample_index % 4 == 0:
                found, _weights = hog.detectMultiScale(
                    gray, winStride=(8, 8), padding=(8, 8), scale=1.05
                )
                for x, y, w, h in found:
                    if not any(x <= fx + fw / 2 <= x + w and y <= fy + fh / 2 <= y + h
                               for fx, fy, fw, fh, _kind in faces):
                        people.append((int(x), int(y), int(w), int(h), "person"))
            detections = faces + people

            predicted: dict[int, tuple[float, float]] = {}
            if previous_gray is not None and tracks:
                track_ids = list(tracks)
                points = [
                    [[tracks[track_id]["center"][0] * scale,
                      tracks[track_id]["center"][1] * scale]]
                    for track_id in track_ids
                ]
                flowed, status, _errors = cv2.calcOpticalFlowPyrLK(
                    previous_gray, gray, np.float32(points), None
                )
                if flowed is not None and status is not None:
                    for track_id, point, valid in zip(track_ids, flowed, status):
                        if valid[0]:
                            predicted[track_id] = (
                                float(point[0][0]) / scale, float(point[0][1]) / scale
                            )

            positions: dict[int, tuple[float, float]] = {}
            unmatched_tracks = set(tracks)
            for x, y, box_width, box_height, kind in detections:
                center = ((x + box_width / 2) / scale, (y + box_height / 2) / scale)
                threshold = max(72.0, 0.12 * (source_width**2 + source_height**2) ** 0.5)
                candidate_id = min(
                    unmatched_tracks,
                    key=lambda track_id: (
                        (predicted.get(track_id, tracks[track_id]["center"])[0] - center[0]) ** 2
                        + (predicted.get(track_id, tracks[track_id]["center"])[1] - center[1]) ** 2
                    ),
                    default=None,
                )
                if candidate_id is not None:
                    old_center = predicted.get(candidate_id, tracks[candidate_id]["center"])
                    distance = ((old_center[0] - center[0]) ** 2 + (old_center[1] - center[1]) ** 2) ** 0.5
                    if distance > threshold:
                        candidate_id = None
                if candidate_id is None:
                    candidate_id = next_track_id
                    next_track_id += 1
                    tracks[candidate_id] = {
                        "center": center, "kind": kind, "area": box_width * box_height,
                        "observations": 0, "mouth_activity": 0.0, "mouth_samples": 0,
                        "previous_mouth": None,
                    }
                else:
                    unmatched_tracks.discard(candidate_id)
                track = tracks[candidate_id]
                track["center"] = center
                track["kind"] = kind
                track["area"] = max(track["area"], box_width * box_height)
                track["observations"] += 1
                positions[candidate_id] = center
                if kind == "face":
                    mouth = gray[
                        min(gray.shape[0], y + int(box_height * 0.55)):
                        min(gray.shape[0], y + box_height),
                        x:min(gray.shape[1], x + box_width),
                    ]
                    if mouth.size:
                        mouth = cv2.resize(mouth, (32, 16))
                        old_mouth = track["previous_mouth"]
                        if old_mouth is not None:
                            motion = float(cv2.absdiff(mouth, old_mouth).mean())
                            energy_index = max(0, int(timestamp))
                            energy = (
                                audio_energy_by_second[energy_index]
                                if audio_energy_by_second and energy_index < len(audio_energy_by_second)
                                else 0.0
                            )
                            track["mouth_activity"] += motion * energy
                            track["mouth_samples"] += 1
                        track["previous_mouth"] = mouth

            for track_id in unmatched_tracks:
                if track_id in predicted:
                    tracks[track_id]["center"] = predicted[track_id]
                    positions[track_id] = predicted[track_id]
            frame_positions.append(positions)
            previous_gray = gray
    finally:
        capture.release()

    face_tracks = [
        track_id for track_id, track in tracks.items()
        if track["kind"] == "face" and track["observations"] >= 2
    ]
    active_track = None
    if audio_energy_by_second and face_tracks:
        ranked_speakers = sorted(
            face_tracks,
            key=lambda track_id: tracks[track_id]["mouth_activity"]
            / max(1, tracks[track_id]["mouth_samples"]),
            reverse=True,
        )
        best_score = (
            tracks[ranked_speakers[0]]["mouth_activity"]
            / max(1, tracks[ranked_speakers[0]]["mouth_samples"])
        )
        next_score = (
            tracks[ranked_speakers[1]]["mouth_activity"]
            / max(1, tracks[ranked_speakers[1]]["mouth_samples"])
            if len(ranked_speakers) > 1 else 0
        )
        if best_score > 0 and (
            len(ranked_speakers) == 1
            or best_score > next_score * 1.25
        ):
            active_track = ranked_speakers[0]

    person_tracks = [
        track_id for track_id, track in tracks.items()
        if track["kind"] == "person" and track["observations"] >= 2
    ]
    primary_tracks = face_tracks or person_tracks
    if not primary_tracks:
        return []

    points: list[tuple[float, float, float]] = []
    for index, timestamp in enumerate(sample_times):
        positions = frame_positions[index] if index < len(frame_positions) else {}
        visible = [
            track_id for track_id in primary_tracks
            if track_id in positions
        ]
        if not visible:
            continue
        center_x, center_y = _select_subject_center(
            visible, positions, tracks, active_track, crop_width, crop_height
        )
        points.append((timestamp - start, center_x, center_y))

    return _smooth_track(points, source_width, source_height)


def _crop_coordinate_expression(
    points: list[tuple[float, float, float]],
    axis: int,
    crop_size: int,
    source_size: int,
) -> str:
    if not points or crop_size >= source_size:
        return "0"
    offsets = []
    for timestamp, x, y in points:
        center = (x, y)[axis]
        offsets.append((
            timestamp,
            max(0.0, min(source_size - crop_size, center - crop_size / 2)),
        ))
    expression = f"{offsets[-1][1]:.2f}"
    for (time_a, offset_a), (time_b, offset_b) in reversed(list(zip(offsets, offsets[1:]))):
        duration = max(0.001, time_b - time_a)
        interpolated = f"{offset_a:.2f}+({offset_b - offset_a:.2f})*(t-{time_a:.3f})/{duration:.3f}"
        expression = f"if(lt(t\\,{time_b:.3f})\\,{interpolated}\\,{expression})"
    if offsets:
        first_time, first_offset = offsets[0]
        expression = (
            f"if(lt(t\\,{first_time:.3f})\\,{first_offset:.2f}\\,{expression})"
            if first_time > 0 else expression
        )
    return expression


def _crop_filter(
    source: Path,
    start: float,
    end: float,
    source_width: int,
    source_height: int,
    aspect_ratio: str,
    face_aware: bool = True,
    audio_energy_by_second: list[float] | None = None,
) -> str:
    sizes = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
    output_width, output_height = sizes[aspect_ratio]
    target = output_width / output_height
    source_ratio = source_width / max(1, source_height)
    if source_ratio >= target:
        crop_height = source_height - (source_height % 2)
        crop_width = int(crop_height * target) - (int(crop_height * target) % 2)
    else:
        crop_width = source_width - (source_width % 2)
        crop_height = int(crop_width / target) - (int(crop_width / target) % 2)
    points = (
        _track_subjects(
            source, start, end, source_width, source_height, crop_width, crop_height,
            audio_energy_by_second,
        )
        if face_aware and (crop_width < source_width or crop_height < source_height)
        else []
    )
    if source_ratio >= target:
        crop_x = _crop_coordinate_expression(points, 0, crop_width, source_width)
        crop_y = 0
    else:
        crop_x = 0
        crop_y = _crop_coordinate_expression(points, 1, crop_height, source_height)
    if not points:
        if source_ratio >= target:
            crop_x = (source_width - crop_width) // 2
        else:
            crop_y = (source_height - crop_height) // 2
    return f"crop={crop_width}:{crop_height}:{crop_x}:{crop_y},scale={output_width}:{output_height},setsar=1"


def _escape_filter_path(path: str) -> str:
    # Filter arguments need their own escaping layer (FFmpeg filtergraph syntax).
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")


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
    audio_energy_by_second: list[float] | None = None,
) -> list[str]:
    output_dir = output_path.parent
    filters = [
        _crop_filter(
            source_path, start, end, source_width, source_height, aspect_ratio, face_aware,
            audio_energy_by_second,
        )
    ]
    if subtitle_path:
        alignment = {"bottom": 2, "middle": 5, "top": 8}[caption_position]
        margin = 85 if caption_position == "bottom" else 40
        filters.append(
            f"subtitles={_escape_filter_path(subtitle_path.name)}:"
            f"force_style='FontName=Arial,FontSize={caption_font_size},"
            f"PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=1,"
            f"Outline=2,Shadow=1,Alignment={alignment},MarginV={margin}'"
        )
    if title.strip():
        title_file = output_dir / (output_path.stem + "_title.txt")
        title_file.write_text(title.strip().replace(chr(13), " ").replace(chr(10), " "), encoding="utf-8")
        filters.append(
            f"drawtext=textfile={_escape_filter_path(title_file.name)}:"
            "fontcolor=white:fontsize=54:box=1:boxcolor=black@0.55:"
            "boxborderw=18:x=(w-text_w)/2:y=70"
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
    if needs_video_graph:
        complex_parts.append(f"[0:v]{','.join(filters)}[base]")
        current_video = "base"
        if logo_path:
            complex_parts.append(f"[{logo_index}:v]scale=220:-1[logo]")
            next_video = "withlogo" if broll_path else "vout"
            complex_parts.append(
                f"[{current_video}][logo]overlay=W-w-36:H-h-36:shortest=1[{next_video}]"
            )
            current_video = next_video
        if broll_path:
            dimensions = {
                "9:16": (1080, 1920), "4:5": (1080, 1350),
                "1:1": (1080, 1080), "16:9": (1920, 1080),
            }
            out_width, out_height = dimensions[aspect_ratio]
            complex_parts.append(
                f"[{broll_index}:v]scale={out_width}:{out_height}:"
                f"force_original_aspect_ratio=increase,crop={out_width}:{out_height}[broll]"
            )
            local_start = max(0.0, broll_start)
            local_end = min(end - start, broll_end if broll_end is not None else end - start)
            complex_parts.append(
                f"[{current_video}][broll]overlay=0:0:"
                f"enable='between(t,{local_start:.3f},{local_end:.3f})':shortest=1[vout]"
            )
        elif not logo_path:
            complex_parts.append("[base]null[vout]")

    if music_path:
        # Keep original speech when present; mix a quieter music bed underneath.
        probe = _run([
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_type", "-of", "json", str(source_path),
        ])
        has_source_audio = bool(json.loads(probe).get("streams"))
        if has_source_audio:
            complex_parts.append("[0:a:0]volume=1.0[original_audio]")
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
        command.extend(["-filter_complex", ";".join(complex_parts), "-map", "[vout]"])
        command.extend(["-map", "[aout]"] if music_path else ["-map", "0:a?"])
    else:
        command.extend(["-vf", ",".join(filters), "-map", "0:v:0", "-map", "0:a?"])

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
    audio_energy_by_second: list[float] | None = None,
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
    if burn_captions and (caption_text.strip() or words):
        subtitle_path = output_path.with_suffix(".srt")
        if caption_text.strip():
            write_custom_srt(caption_text, end - start, subtitle_path)
        else:
            write_srt(words, start, end, subtitle_path)
        subtitle_url = f"/subtitles/{output_path.parent.name}/{subtitle_path.name}"

    command = _render_command(
        source_path, output_path, start, end, aspect_ratio,
        source_width, source_height,
        subtitle_path if subtitle_path and subtitle_path.stat().st_size else None,
        caption_position, caption_font_size, title, face_aware,
        logo_path=logo_path, music_path=music_path, music_volume=music_volume,
        broll_path=broll_path, broll_start=broll_start, broll_end=broll_end,
        audio_energy_by_second=audio_energy_by_second,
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
    audio_energy = None
    try:
        audio_energy = _audio_energy_by_second(source_path)
        _apply_audio_energy(candidates, audio_energy)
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
            "bottom", 18, "", True, audio_energy_by_second=audio_energy,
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
