from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.pipeline import (
    _apply_audio_emotions,
    _apply_audio_energy,
    _apply_scene_changes,
    _apply_speaker_turns,
    _audio_emotion_predictions,
    _audio_energy_by_second,
    _scene_change_times,
    _speaker_turns,
    probe_video,
)
from app.scoring import Word, rank_windows, words_to_windows


def temporal_iou(left: dict[str, float], right: dict[str, float]) -> float:
    intersection = max(0.0, min(left["end"], right["end"]) - max(left["start"], right["start"]))
    union = max(left["end"], right["end"]) - min(left["start"], right["start"])
    return intersection / union if union else 0.0


def evaluate_ranges(
    selected: list[dict[str, Any]],
    expected: list[dict[str, float]],
    iou_threshold: float,
) -> dict[str, float | int]:
    pairs = sorted(
        (
            (temporal_iou(candidate, label), candidate_index, label_index)
            for candidate_index, candidate in enumerate(selected)
            for label_index, label in enumerate(expected)
        ),
        reverse=True,
    )
    matched_candidates: set[int] = set()
    matched_labels: set[int] = set()
    for iou, candidate_index, label_index in pairs:
        if iou < iou_threshold:
            break
        if candidate_index not in matched_candidates and label_index not in matched_labels:
            matched_candidates.add(candidate_index)
            matched_labels.add(label_index)
    precision = len(matched_candidates) / len(selected) if selected else 0.0
    recall = len(matched_labels) / len(expected) if expected else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "matches": len(matched_labels),
        "selected": len(selected),
        "expected": len(expected),
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
    }


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate selected source ranges against human-labeled highlights."
    )
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--transcript", required=True, type=Path)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--clip-count", type=int, default=5)
    parser.add_argument("--min-seconds", type=int, default=15)
    parser.add_argument("--max-seconds", type=int, default=60)
    parser.add_argument("--iou-threshold", type=float, default=0.3)
    args = parser.parse_args()
    if args.clip_count < 1 or args.min_seconds < 1 or args.max_seconds < args.min_seconds:
        parser.error("clip count and minimum duration must be positive; max must be >= min.")
    if not 0 < args.iou_threshold <= 1:
        parser.error("IoU threshold must be greater than 0 and at most 1.")

    raw_words = _read_json(args.transcript)
    if isinstance(raw_words, dict):
        raw_words = raw_words.get("transcript_words", [])
    words = [
        Word(float(item["start"]), float(item["end"]), str(item["text"]))
        for item in raw_words
    ]
    expected = [
        {"start": float(item["start"]), "end": float(item["end"])}
        for item in _read_json(args.labels)
    ]
    if not words or not expected:
        parser.error("transcript and highlight labels must both contain entries.")

    duration, _width, _height = probe_video(args.video)
    candidates = words_to_windows(
        words, duration, args.min_seconds, args.max_seconds
    )
    _apply_audio_energy(candidates, _audio_energy_by_second(args.video))
    _apply_scene_changes(candidates, _scene_change_times(args.video))
    _apply_speaker_turns(candidates, _speaker_turns(args.video))
    predictions = _audio_emotion_predictions(args.video, candidates)
    if predictions:
        _apply_audio_emotions(candidates, predictions)
    selected = rank_windows(candidates, args.clip_count)
    report = evaluate_ranges(selected, expected, args.iou_threshold)
    report["selected_ranges"] = [
        {
            "start": round(candidate["start"], 2),
            "end": round(candidate["end"], 2),
            "score": candidate["score"],
            "reason": candidate["reason"],
        }
        for candidate in selected
    ]
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
