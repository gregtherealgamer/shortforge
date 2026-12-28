from app.pipeline import (
    _crop_coordinate_expression,
    _fallback_windows,
    _select_subject_center,
    _smooth_track,
    _track_subjects,
)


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


def test_smooth_track_dampens_subject_jumps_and_clamps_to_frame():
    points = _smooth_track(
        [(0.0, 100.0, 40.0), (0.5, 500.0, -20.0)],
        source_width=480,
        source_height=270,
    )

    assert points == [(0.0, 100.0, 40.0), (0.5, 240.0, 19.0)]


def test_crop_expression_interpolates_between_tracked_positions():
    expression = _crop_coordinate_expression(
        [(0.0, 160.0, 90.0), (1.0, 420.0, 90.0)],
        axis=0,
        crop_size=200,
        source_size=640,
    )

    assert "if(lt(t\\,1.000)" in expression
    assert "60.00+(260.00)*(t-0.000)/1.000" in expression


def test_multiple_subjects_are_grouped_or_prioritized_to_fit_the_crop():
    positions = {1: (200.0, 100.0), 2: (260.0, 120.0), 3: (500.0, 100.0)}
    tracks = {1: {"area": 900}, 2: {"area": 500}, 3: {"area": 700}}

    assert _select_subject_center([1, 2], positions, tracks, None, 100, 100) == (230.0, 110.0)
    assert _select_subject_center([1, 3], positions, tracks, 3, 100, 100) == (500.0, 100.0)
    assert _select_subject_center([1, 3], positions, tracks, None, 100, 100) == (200.0, 100.0)


def test_reframing_falls_back_to_center_when_opencv_is_unavailable(tmp_path, monkeypatch):
    import builtins
    import app.pipeline as pipeline

    original_import = builtins.__import__

    def without_opencv(name, *args, **kwargs):
        if name == "cv2":
            raise ImportError("OpenCV is not installed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_opencv)

    assert _track_subjects(
        tmp_path / "synthetic.mp4", 0.0, 1.0, 640, 360, 202, 360
    ) == []
    assert pipeline._crop_filter(
        tmp_path / "synthetic.mp4", 0.0, 1.0, 640, 360, "9:16"
    ).startswith("crop=202:360:219:0")
