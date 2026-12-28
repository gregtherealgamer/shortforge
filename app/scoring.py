from __future__ import annotations

import re
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any


@dataclass
class Word:
    start: float
    end: float
    text: str


# Transparent, editable heuristics; this is not a prediction of views.
HOOKS = {
    "why", "how", "what", "secret", "mistake", "never", "best", "worst", "truth",
    "actually", "imagine", "because", "important", "surprising", "nobody", "everyone",
    "first", "only",
}
EMOTION = {
    "love", "hate", "crazy", "amazing", "terrible", "excited", "afraid", "fear",
    "incredible", "shocking", "surprised", "angry", "beautiful", "fail", "success",
    "win", "lose",
}
SEMANTIC_CUES = {
    "because", "therefore", "so", "but", "however", "although", "instead",
    "which", "means", "result", "consequently",
}


@dataclass(frozen=True)
class ScoreWeights:
    hook: float = 18
    emotion: float = 10
    delivery: float = 8
    specificity: float = 8
    prompt: float = 10
    semantic: float = 10
    coherence: float = 8
    semantic_model: float = 10

    @classmethod
    def from_environment(cls) -> "ScoreWeights":
        defaults = cls()
        values: dict[str, float] = {}
        for field in defaults.__dataclass_fields__:
            name = f"SHORTFORGE_HIGHLIGHT_WEIGHT_{field.upper()}"
            raw = os.getenv(name)
            if raw is None:
                continue
            try:
                value = float(raw)
            except ValueError as exc:
                raise ValueError(f"{name} must be a number between 0 and 30.") from exc
            if not 0 <= value <= 30:
                raise ValueError(f"{name} must be a number between 0 and 30.")
            values[field] = value
        return cls(**{
            field: values.get(field, getattr(defaults, field))
            for field in defaults.__dataclass_fields__
        })


def _clean(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def score_text(
    text: str,
    duration: float,
    prompt: str = "",
    weights: ScoreWeights | None = None,
) -> tuple[int, str]:
    score, reason, _breakdown = _score_text_components(text, duration, prompt, weights)
    return score, reason


def _score_text_components(
    text: str,
    duration: float,
    prompt: str,
    weights: ScoreWeights | None = None,
) -> tuple[int, str, dict[str, float]]:
    tokens = [_clean(token) for token in text.split()]
    tokens = [token for token in tokens if token]
    if not tokens:
        return 35, "Limited spoken content", {}

    weights = weights or ScoreWeights.from_environment()
    count = len(tokens)
    rate = count / max(duration, 1)
    hook_count = sum(token in HOOKS for token in tokens)
    emotion_count = sum(token in EMOTION for token in tokens)
    questions = text.count("?")
    emphatic = text.count("!")
    numbers = sum(any(char.isdigit() for char in token) for token in tokens)
    semantic_count = sum(token in SEMANTIC_CUES for token in tokens)
    sentence_count = len(re.findall(r"[.!?](?:[\"')\]]?)(?:\s|$)", text))
    complete_thought = bool(re.search(r"[.!?][\"')\]]?\s*$", text.strip()))
    model_coherence = _semantic_model_coherence(text)
    prompt_terms = {_clean(token) for token in prompt.split() if len(_clean(token)) > 3}
    prompt_hits = sum(token in prompt_terms for token in tokens)

    breakdown = {
        "hook": min(weights.hook, hook_count * 4),
        "emotion": min(weights.emotion, emotion_count * 3),
        "delivery": min(weights.delivery, questions * 4 + emphatic * 2),
        "specificity": min(weights.specificity, numbers * 2),
        "prompt": min(weights.prompt, prompt_hits * 3),
        "semantic": min(weights.semantic, semantic_count * 3),
        "coherence": min(weights.coherence, sentence_count * 2 + int(complete_thought) * 2),
        "semantic_model": round(weights.semantic_model * model_coherence),
    }
    score = 36 + sum(breakdown.values())
    score += max(-10, min(4, (rate - 2.0) * 2.5))
    if count < 20:
        score -= 8
    if duration < 12:
        score -= 8
    score = max(0, min(99, round(score)))

    reasons = []
    if breakdown["hook"]:
        reasons.append("strong opening language")
    if breakdown["emotion"]:
        reasons.append("emotional wording")
    if breakdown["delivery"]:
        reasons.append("expressive punctuation")
    if breakdown["prompt"]:
        reasons.append("matches your prompt")
    if semantic_count:
        reasons.append("explanation or contrast")
    if model_coherence:
        reasons.append("semantically coherent")
    if complete_thought:
        reasons.append("complete thought")
    if not reasons:
        reasons.append("balanced speech segment")
    return score, ", ".join(reasons).capitalize(), breakdown


def words_to_windows(
    words: list[Word],
    duration: float,
    min_seconds: int,
    max_seconds: int,
    prompt: str = "",
) -> list[dict[str, Any]]:
    """Build overlapping sentence-aligned windows, then score each window."""
    if not words:
        return []
    words = sorted(words, key=lambda word: (word.start, word.end))

    sentences: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        if current and word.start - current[-1].end > 1.15:
            sentences.append(current)
            current = []
        current.append(word)
        if re.search(r"[.!?][\"')\]]?$", word.text):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)

    groups: list[list[Word]] = []
    group: list[Word] = []
    for sentence in sentences:
        if not group:
            group = list(sentence)
            continue
        proposed = sentence[-1].end - group[0].start
        if proposed <= max_seconds:
            group.extend(sentence)
        else:
            if group[-1].end - group[0].start >= min_seconds * 0.65:
                groups.append(group)
            group = list(sentence)
    if group and group[-1].end - group[0].start >= min_seconds * 0.65:
        groups.append(group)

    windows: list[dict[str, Any]] = []
    for utterance in groups:
        span = utterance[-1].end - utterance[0].start
        if span > max_seconds:
            cursor = 0
            while cursor < len(utterance):
                chunk = [utterance[cursor]]
                cursor += 1
                while (
                    cursor < len(utterance)
                    and utterance[cursor].end - chunk[0].start <= max_seconds
                ):
                    chunk.append(utterance[cursor])
                    cursor += 1
                if chunk[-1].end - chunk[0].start >= min_seconds:
                    windows.append(_window(chunk, prompt))
        elif span >= min_seconds * 0.65:
            windows.append(_window(utterance, prompt))

    if not windows and words[-1].end - words[0].start >= min_seconds:
        cursor = 0
        while cursor < len(words):
            chunk = [words[cursor]]
            cursor += 1
            while cursor < len(words) and words[cursor].end - chunk[0].start <= max_seconds:
                chunk.append(words[cursor])
                cursor += 1
            if chunk[-1].end - chunk[0].start >= min_seconds:
                windows.append(_window(chunk, prompt))

    extras: list[dict[str, Any]] = []
    stride = max(8, min_seconds // 2)
    for item in windows:
        span = item["end"] - item["start"]
        if span > min_seconds * 1.7:
            cut = item["start"] + stride
            if cut + min_seconds <= item["end"]:
                sliced = [
                    word for word in words
                    if word.start >= cut and word.end <= min(item["end"], cut + max_seconds)
                ]
                if len(sliced) > 4 and sliced[-1].end - sliced[0].start >= min_seconds:
                    extras.append(_window(sliced, prompt))
    windows.extend(extras)

    for item in windows:
        _refine_window_boundaries(item, words, duration, max_seconds)
    return windows


def _window(words: list[Word], prompt: str) -> dict[str, Any]:
    start = max(0.0, words[0].start - 0.05)
    end = words[-1].end + 0.05
    text = " ".join(word.text for word in words).strip()
    score, reason, breakdown = _score_text_components(text, end - start, prompt)
    return {
        "start": start, "end": end, "text": text, "score": score, "reason": reason,
        "score_breakdown": breakdown,
        "_core_start": words[0].start, "_core_end": words[-1].end,
    }


def _refine_window_boundaries(
    candidate: dict[str, Any],
    words: list[Word],
    duration: float,
    max_seconds: int,
) -> None:
    core_start = candidate.pop("_core_start", candidate["start"])
    core_end = candidate.pop("_core_end", candidate["end"])
    previous_end = max(
        (word.end for word in words if word.end <= core_start),
        default=0.0,
    )
    following_start = min(
        (word.start for word in words if word.start >= core_end),
        default=duration,
    )
    before_gap = max(0.0, core_start - previous_end)
    after_gap = max(0.0, following_start - core_end)
    start_padding = min(0.4, before_gap * 0.45) if before_gap > 0.15 else 0.05
    end_padding = min(0.45, after_gap * 0.45) if after_gap > 0.15 else 0.05
    padding_total = start_padding + end_padding
    core_duration = core_end - core_start
    available_padding = max(0.0, max_seconds - core_duration)
    if padding_total > available_padding:
        scale = available_padding / padding_total if padding_total else 0.0
        start_padding *= scale
        end_padding *= scale
    candidate["start"] = max(0.0, core_start - start_padding)
    candidate["end"] = min(duration, core_end + end_padding)


_SEMANTIC_MODEL = None


def _semantic_model_coherence(text: str) -> float:
    model_path = os.getenv("SHORTFORGE_SEMANTIC_MODEL", "").strip()
    if not model_path:
        return 0.0
    if not Path(model_path).is_dir():
        raise ValueError("SHORTFORGE_SEMANTIC_MODEL must point to a local model directory.")
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+", text)
        if len(sentence.split()) >= 3
    ]
    if len(sentences) < 2:
        return 0.0
    global _SEMANTIC_MODEL
    if _SEMANTIC_MODEL is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "Semantic model scoring is configured but sentence-transformers is not installed."
            ) from exc
        _SEMANTIC_MODEL = SentenceTransformer(model_path, local_files_only=True)
    embeddings = _SEMANTIC_MODEL.encode(sentences, normalize_embeddings=True)
    similarities = [
        max(0.0, min(1.0, float(sum(a * b for a, b in zip(left, right)))))
        for left, right in zip(embeddings, embeddings[1:])
    ]
    return sum(similarities) / len(similarities)


def rank_windows(windows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    ranked = sorted(
        windows,
        key=lambda item: (item["score"], item["end"] - item["start"]),
        reverse=True,
    )
    chosen: list[dict[str, Any]] = []
    for candidate in ranked:
        overlaps = False
        for existing in chosen:
            intersection = max(
                0.0,
                min(candidate["end"], existing["end"]) - max(candidate["start"], existing["start"]),
            )
            union = max(candidate["end"], existing["end"]) - min(
                candidate["start"], existing["start"]
            )
            overlap_ratio = intersection / union if union else 0.0
            text_similarity = _text_similarity(
                str(candidate.get("text", "")), str(existing.get("text", ""))
            )
            if overlap_ratio > 0.55 or text_similarity >= 0.8:
                overlaps = True
                break
        if not overlaps:
            chosen.append(candidate)
        if len(chosen) >= limit:
            break
    return sorted(chosen, key=lambda item: item["start"])


def _text_similarity(left: str, right: str) -> float:
    left_terms = {_clean(token) for token in left.split()} - {""}
    right_terms = {_clean(token) for token in right.split()} - {""}
    union = left_terms | right_terms
    return len(left_terms & right_terms) / len(union) if union else 0.0
