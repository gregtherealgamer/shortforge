from app.pipeline import _apply_audio_energy, write_custom_srt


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
