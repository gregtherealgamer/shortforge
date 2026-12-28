import pytest

from app.scoring import ScoreWeights, Word, rank_windows, score_text, words_to_windows


def test_score_rewards_hooks_and_prompt_matches():
    plain, _ = score_text("Today we are talking about a few things", 12)
    strong, reason = score_text("Why is this the biggest mistake? The surprising truth is nobody tells you!", 12, "surprising mistake")
    assert strong > plain
    assert "prompt" in reason.lower()


def test_words_are_grouped_into_time_bounded_windows():
    tokens = ["Why", "does", "this", "matter?", "Because", "the", "first", "mistake", "is", "obvious."]
    words = [Word(i * 2.0, i * 2.0 + 0.7, token) for i, token in enumerate(tokens)]
    windows = words_to_windows(words, duration=30, min_seconds=8, max_seconds=16)
    assert windows
    assert all(0 <= item["start"] < item["end"] <= 30 for item in windows)
    assert all(item["end"] - item["start"] <= 16.1 for item in windows)


def test_rank_windows_deduplicates_heavy_overlap():
    windows = [
        {"start": 0, "end": 30, "score": 80},
        {"start": 2, "end": 29, "score": 90},
        {"start": 40, "end": 70, "score": 75},
    ]
    ranked = rank_windows(windows, limit=5)
    assert len(ranked) == 2
    assert ranked[0]["start"] == 2


def test_explanatory_context_scores_above_disconnected_filler():
    coherent, reason = score_text(
        "The first test failed. Because the cache was stale, the result was wrong.",
        14,
    )
    filler, _ = score_text(
        "We had some things and then there were other things, and that was all.",
        14,
    )
    assert coherent > filler
    assert "explanation or contrast" in reason.lower()


def test_configured_weights_can_disable_a_signal():
    text = "Why is this ordinary process useful?"
    default, _ = score_text(text, 14)
    without_hooks, _ = score_text(text, 14, weights=ScoreWeights(hook=0))
    assert default > without_hooks


def test_environment_weight_is_applied_and_invalid_values_are_rejected(monkeypatch):
    text = "Why is this ordinary process useful?"
    monkeypatch.setenv("SHORTFORGE_HIGHLIGHT_WEIGHT_HOOK", "0")
    without_hooks, _ = score_text(text, 14)
    monkeypatch.setenv("SHORTFORGE_HIGHLIGHT_WEIGHT_HOOK", "18")
    with_hooks, _ = score_text(text, 14)
    assert with_hooks > without_hooks
    monkeypatch.setenv("SHORTFORGE_HIGHLIGHT_WEIGHT_HOOK", "-1")
    with pytest.raises(ValueError, match="between 0 and 30"):
        score_text(text, 14)


def test_rank_windows_deduplicates_repeated_text_even_without_overlap():
    windows = [
        {"start": 0, "end": 10, "score": 80, "text": "The same point matters because it changes everything"},
        {"start": 30, "end": 40, "score": 75, "text": "The same point matters because it changes everything"},
        {"start": 50, "end": 60, "score": 70, "text": "A different example teaches a useful lesson"},
    ]
    ranked = rank_windows(windows, limit=5)
    assert len(ranked) == 2
    assert ranked[0]["start"] == 0


def test_score_breakdown_is_exposed_for_explanation():
    words = [
        Word(1.0, 1.4, "Because"),
        Word(1.5, 1.9, "it"),
        Word(2.0, 2.4, "matters."),
    ]
    candidate = words_to_windows(words, duration=5, min_seconds=1, max_seconds=4)[0]
    assert candidate["score_breakdown"]["semantic"] > 0
    assert candidate["score_breakdown"]["coherence"] > 0


def test_clip_boundaries_include_contextual_pause_without_exceeding_limit():
    words = [
        Word(2.0, 2.25, "This"),
        Word(2.3, 2.55, "is"),
        Word(2.6, 2.9, "a"),
        Word(3.0, 3.3, "payoff."),
    ]
    candidate = words_to_windows(words, duration=10, min_seconds=1, max_seconds=3)[0]
    assert candidate["start"] < words[0].start
    assert candidate["end"] > words[-1].end
    assert candidate["end"] - candidate["start"] <= 3
