import shutil
import subprocess

import pytest

from app.pipeline import process_video, render_clip
from app.scoring import Word


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg/FFprobe are required for media integration tests",
)


def run(command):
    subprocess.run(command, check=True, capture_output=True, text=True)


def test_render_trim_crop_title_logo_captions_broll_and_music(tmp_path):
    source = tmp_path / "source.mp4"
    logo = tmp_path / "logo.png"
    music = tmp_path / "music.wav"
    broll = tmp_path / "broll.mp4"
    output = tmp_path / "clip_01_edited.mp4"

    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ])
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=red:s=72x72:d=1",
        "-frames:v", "1", str(logo),
    ])
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
        str(music),
    ])
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=160x120:r=24:d=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(broll),
    ])

    result = render_clip(
        source_path=source,
        output_path=output,
        start=1.0,
        end=3.0,
        aspect_ratio="9:16",
        words=[],
        burn_captions=True,
        caption_text="A custom caption from the editor",
        title="Integration smoke test",
        logo_path=logo,
        music_path=music,
        music_volume=0.1,
        broll_path=broll,
        broll_start=0.5,
        broll_end=1.5,
    )
    assert output.is_file()
    assert result["duration"] == 2.0
    subtitle = output.with_suffix(".srt")
    assert subtitle.is_file()
    assert "A custom caption from the editor" in subtitle.read_text()

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height",
         "-of", "json", str(output)],
        check=True, capture_output=True, text=True,
    )
    metadata = __import__("json").loads(probe.stdout)
    assert float(metadata["format"]["duration"]) <= 2.2
    video = next(stream for stream in metadata["streams"] if "width" in stream)
    assert (video["width"], video["height"]) == (1080, 1920)

    pip_output = tmp_path / "clip_01_pip.mp4"
    render_clip(
        source_path=source,
        output_path=pip_output,
        start=1.0,
        end=3.0,
        aspect_ratio="9:16",
        words=[],
        logo_path=logo,
        logo_position="top-left",
        music_path=music,
        music_volume=0.1,
        source_volume=0.6,
        broll_path=broll,
        broll_start=0.5,
        broll_end=1.5,
        broll_position="bottom-right",
        transition="fade",
    )
    assert pip_output.is_file()


def test_render_word_captions_animation_text_overlay_and_fade(tmp_path):
    source = tmp_path / "source.mp4"
    output = tmp_path / "clip_01_edited.mp4"
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ])
    result = render_clip(
        source_path=source,
        output_path=output,
        start=0.5,
        end=4.5,
        aspect_ratio="9:16",
        words=[],
        caption_words=[
            {"start": 0.7, "end": 1.0, "text": "Edited"},
            {"start": 1.1, "end": 1.4, "text": "word"},
        ],
        caption_style="bold",
        caption_animation="pop",
        text_overlay="A timed overlay",
        text_overlay_start=0.4,
        text_overlay_end=2.2,
        transition="fade",
    )
    assert output.is_file()
    ass = output.with_suffix(".ass").read_text()
    assert "Edited" in ass and "word" in ass
    assert r"\fscx80" in ass
    srt = output.with_suffix(".srt").read_text()
    assert srt.count("-->") == 1
    assert "Edited word" in srt
    assert result["subtitle_url"].endswith(".srt")


def test_full_video_job_from_transcript_to_generated_short(tmp_path, monkeypatch):
    import app.pipeline as pipeline

    source = tmp_path / "long_source.mp4"
    output_dir = tmp_path / "generated"
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=12",
        "-f", "lavfi", "-i", "sine=frequency=330:duration=12",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ])
    transcript_words = [
        Word(index * 0.5 + 0.2, index * 0.5 + 0.48,
             ("Why" if index == 0 else f"word{index}") + ("." if index == 19 else ""))
        for index in range(20)
    ]
    monkeypatch.setattr(
        pipeline, "transcribe",
        lambda *_args: (transcript_words, "Why " + " ".join(word.text for word in transcript_words[1:])),
    )
    monkeypatch.setattr(pipeline, "_audio_energy_by_second", lambda _source: [100.0] * 12)

    progress = []
    result = process_video(
        source_path=source,
        job_id="abc123abc123",
        output_dir=output_dir,
        options={
            "clip_count": 1,
            "min_seconds": 8,
            "max_seconds": 10,
            "aspect_ratio": "9:16",
            "prompt": "important",
            "language": "en",
        },
        progress_callback=lambda value, message: progress.append((value, message)),
    )
    assert len(result["clips"]) == 1
    assert result["transcript_words"]
    assert (output_dir / "clip_01.mp4").is_file()
    assert (output_dir / "clip_01.srt").is_file()
    assert progress[0][0] == 5
    assert progress[-1][0] >= 90
