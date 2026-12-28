from app.pipeline import _fallback_windows


def test_fallback_samples_across_long_video():
    windows = _fallback_windows(duration=1800, min_seconds=20, max_seconds=50, limit=8)
    assert len(windows) == 8
    assert windows[0]["start"] == 0
    assert windows[-1]["end"] == 1800
    assert all(20 <= item["end"] - item["start"] <= 50 for item in windows)


def test_fallback_short_source_returns_single_window():
    windows = _fallback_windows(duration=24, min_seconds=20, max_seconds=50, limit=10)
    assert len(windows) == 1
    assert windows[0]["start"] == 0
    assert windows[0]["end"] == 24
