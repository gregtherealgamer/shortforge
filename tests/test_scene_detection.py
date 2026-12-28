import shutil
import subprocess

import pytest

from app.pipeline import _scene_change_times


@pytest.mark.skipif(
    not shutil.which("ffmpeg"),
    reason="FFmpeg is required for the synthetic scene benchmark",
)
def test_scene_detector_finds_a_synthetic_hard_cut(tmp_path):
    source = tmp_path / "two_scenes.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=c=red:s=64x64:r=10:d=1",
            "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=10:d=1",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-y", str(source),
        ],
        check=True,
        capture_output=True,
    )
    changes = _scene_change_times(source)
    assert any(0.8 <= timestamp <= 1.2 for timestamp in changes)
