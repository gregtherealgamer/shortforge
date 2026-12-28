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


def test_render_trim_crop_title_logo_and_background_music(tmp_path):
    source = tmp_path / "source.mp4"
    logo = tmp_path / "logo.png"
    music = tmp_path / "music.wav"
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

    result = render_clip(
        source_path=source,
        output_path=output,
        start=1.0,
        end=3.0,
        aspect_ratio="9:16",
        words=[],
        burn_captions=False,
        title="Integration smoke test",
        logo_path=logo,
        music_path=music,
        music_volume=0.1,
    )
    assert output.is_file()
    assert result["duration"] == 2.0
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(output)],
        check=True, capture_output=True, text=True,
    )
    assert float(probe.stdout.strip()) <= 2.2
