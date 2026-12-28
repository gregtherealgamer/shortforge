from app.scoring import Word, rank_windows, score_text, words_to_windows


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
