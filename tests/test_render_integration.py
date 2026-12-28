import shutil
import subprocess

import pytest

from app.pipeline import render_clip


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
