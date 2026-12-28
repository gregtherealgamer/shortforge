import xml.etree.ElementTree as ET

from app.exports import build_fcpxml


def test_fcpxml_contains_source_references_and_trimmed_segments(tmp_path):
    source = tmp_path / "recording with spaces.mp4"
    source.write_bytes(b"fixture")
    job = {
        "source_path": str(source),
        "filename": "Interview.mp4",
        "duration": 120.0,
        "options": {"aspect_ratio": "9:16"},
        "video": {"width": 1920, "height": 1080},
        "clips": [
            {"start": 10.0, "end": 30.0, "title": "First highlight"},
            {
                "start": 50.0, "end": 80.0,
                "title": "Second highlight",
                "edit_settings": {"start": 55.0, "end": 72.0},
            },
        ],
    }
    result = build_fcpxml(job)
    root = ET.fromstring(result)
    sequence = root.find(".//sequence")
    assert sequence is not None
    assert sequence.attrib["duration"] == "37.000s"
    segments = root.findall(".//asset-clip")
    assert len(segments) == 2
    assert segments[0].attrib["start"] == "10.000s"
    assert segments[1].attrib["start"] == "55.000s"
    assert segments[1].attrib["duration"] == "17.000s"
    assert root.find(".//asset").attrib["src"].startswith("file://")


def test_fcpxml_requires_source_file(tmp_path):
    job = {
        "source_path": str(tmp_path / "missing.mp4"),
        "duration": 10,
        "clips": [{"start": 0, "end": 5}],
    }
    try:
        build_fcpxml(job)
        raise AssertionError("Expected missing source to fail")
    except FileNotFoundError:
        pass
