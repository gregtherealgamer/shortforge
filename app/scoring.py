from __future__ import annotations

import re
from dataclasses import dataclass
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


def _clean(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def score_text(text: str, duration: float, prompt: str = "") -> tuple[int, str]:
    tokens = [_clean(token) for token in text.split()]
    tokens = [token for token in tokens if token]
    if not tokens:
        return 35, "Limited spoken content"

    count = len(tokens)
    rate = count / max(duration, 1)
    hook_count = sum(token in HOOKS for token in tokens)
    emotion_count = sum(token in EMOTION for token in tokens)
    questions = text.count("?")
    emphatic = text.count("!")
    numbers = sum(any(char.isdigit() for char in token) for token in tokens)
    prompt_terms = {_clean(token) for token in prompt.split() if len(_clean(token)) > 3}
    prompt_hits = sum(token in prompt_terms for token in tokens)

    score = 42
    score += min(18, hook_count * 4)
    score += min(10, emotion_count * 3)
    score += min(8, questions * 4 + emphatic * 2)
    score += min(8, numbers * 2)
    score += min(10, prompt_hits * 3)
    score += max(-10, min(4, (rate - 2.0) * 2.5))
    if count < 20:
        score -= 8
    if duration < 12:
        score -= 8
    score = max(0, min(99, round(score)))

    reasons = []
    if hook_count:
        reasons.append("strong opening language")
    if emotion_count:
        reasons.append("emotional wording")
    if questions or emphatic:
        reasons.append("expressive delivery in transcript")
    if prompt_hits:
        reasons.append("matches your prompt")
    if not reasons:
        reasons.append("balanced speech segment")
    return score, ", ".join(reasons).capitalize()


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
        item["start"] = max(0.0, item["start"])
        item["end"] = min(duration, item["end"])
    return windows


def _window(words: list[Word], prompt: str) -> dict[str, Any]:
    start, end = words[0].start, words[-1].end
    text = " ".join(word.text for word in words).strip()
    score, reason = score_text(text, end - start, prompt)
    return {"start": start, "end": end, "text": text, "score": score, "reason": reason}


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
            if union and intersection / union > 0.55:
                overlaps = True
                break
        if not overlaps:
            chosen.append(candidate)
        if len(chosen) >= limit:
            break
    return sorted(chosen, key=lambda item: item["start"])
