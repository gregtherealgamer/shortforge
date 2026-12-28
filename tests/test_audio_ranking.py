from app.pipeline import (
    _apply_audio_energy,
    _apply_audio_emotions,
    _apply_scene_changes,
    _apply_speaker_turns,
    write_custom_srt,
)


def test_audio_energy_bonus_rewards_louder_candidate():
    candidates = [
        {"start": 0.0, "end": 2.0, "score": 62, "reason": "Transcript hooks"},
        {"start": 2.0, "end": 4.0, "score": 62, "reason": "Transcript hooks"},
        {"start": 4.0, "end": 6.0, "score": 62, "reason": "Transcript hooks"},
    ]
    _apply_audio_energy(candidates, [10, 10, 20, 20, 100, 100])
    assert candidates[2]["score"] > candidates[0]["score"]
    assert candidates[2]["audio_energy_bonus"] == 6
    assert "audio energy" in candidates[2]["reason"]


def test_audio_energy_never_changes_transcript_score_when_flat():
    candidates = [
        {"start": 0.0, "end": 2.0, "score": 70, "reason": "Good"},
        {"start": 2.0, "end": 4.0, "score": 55, "reason": "Fair"},
    ]
    _apply_audio_energy(candidates, [50, 50, 50, 50, 50])
    assert [item["score"] for item in candidates] == [70, 55]


def test_custom_caption_srt_has_valid_timing_and_text(tmp_path):
    destination = tmp_path / "caption.srt"
    write_custom_srt("A changed caption", 12.5, destination)
    text = destination.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:12,500" in text
    assert "A changed caption" in text


def test_audio_energy_can_change_the_selected_top_clip():
    from app.scoring import rank_windows

    candidates = [
        {"start": 0.0, "end": 2.0, "score": 70, "reason": "Transcript score"},
        {"start": 2.0, "end": 4.0, "score": 68, "reason": "Transcript score"},
        {"start": 4.0, "end": 6.0, "score": 65, "reason": "Transcript score"},
    ]
    _apply_audio_energy(candidates, [10, 10, 20, 20, 100, 100])
    assert rank_windows(candidates, limit=1)[0]["start"] == 4.0


def test_audio_dynamics_adds_explainable_emphasis():
    candidates = [
        {"start": 0.0, "end": 3.0, "score": 60, "reason": "Good"},
        {"start": 3.0, "end": 6.0, "score": 60, "reason": "Good"},
    ]
    _apply_audio_energy(candidates, [30, 30, 30, 5, 60, 5])
    assert candidates[1]["audio_emphasis_bonus"] > candidates[0]["audio_emphasis_bonus"]
    assert "vocal emphasis" in candidates[1]["reason"]


def test_scene_changes_and_speaker_turns_add_transparent_signals():
    candidates = [
        {"start": 0.0, "end": 10.0, "score": 60, "reason": "Good"},
        {"start": 20.0, "end": 30.0, "score": 60, "reason": "Good"},
    ]
    _apply_scene_changes(candidates, [5.0, 25.0])
    _apply_speaker_turns(candidates, [(2.0, 4.0, "A"), (5.0, 8.0, "B")])
    assert candidates[0]["scene_change_count"] == 1
    assert candidates[0]["speaker_count"] == 2
    assert candidates[0]["score"] > candidates[1]["score"]
    assert "multi-speaker" in candidates[0]["reason"]


def test_audio_emotion_model_signal_is_optional_and_explainable():
    candidates = [
        {"start": 0.0, "end": 5.0, "score": 60, "reason": "Good"},
        {"start": 5.0, "end": 10.0, "score": 60, "reason": "Good"},
    ]
    _apply_audio_emotions(candidates, [
        {"label": "excited", "confidence": 0.9},
        {"label": "neutral", "confidence": 0.99},
    ])
    assert candidates[0]["score"] > candidates[1]["score"]
    assert candidates[1]["audio_emotion_bonus"] == 0
    assert "audio emotion cue: excited" in candidates[0]["reason"]
