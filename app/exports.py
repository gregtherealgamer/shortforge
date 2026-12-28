from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def _seconds(value: float) -> str:
    return f"{max(0.0, value):.3f}s"


def build_fcpxml(job: dict[str, Any]) -> str:
    """Create a simple FCPXML timeline referencing the original uploaded source."""
    source_path = Path(job["source_path"]).resolve()
    if not source_path.is_file():
        raise FileNotFoundError("Original source video is no longer available.")

    ratio = job.get("options", {}).get("aspect_ratio", "9:16")
    dimensions = {
        "9:16": (1080, 1920),
        "4:5": (1080, 1350),
        "1:1": (1080, 1080),
        "16:9": (1920, 1080),
    }
    width, height = dimensions.get(ratio, dimensions["9:16"])
    duration = float(job.get("duration") or 0)
    clips = job.get("clips", [])
    if not clips:
        raise ValueError("This project has no clip segments to export.")

    root = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(resources, "format", {
        "id": "r1",
        "name": f"ShortForge_{width}x{height}_30p",
        "frameDuration": "1/30s",
        "width": str(width),
        "height": str(height),
        "colorSpace": "1-1-1 (Rec. 709)",
    })
    source_dimensions = job.get("video", {})
    source_width = int(source_dimensions.get("width") or width)
    source_height = int(source_dimensions.get("height") or height)
    ET.SubElement(resources, "format", {
        "id": "r2",
        "name": f"ShortForge_Source_{source_width}x{source_height}",
        "frameDuration": "1/30s",
        "width": str(source_width),
        "height": str(source_height),
        "colorSpace": "1-1-1 (Rec. 709)",
    })
    asset = ET.SubElement(resources, "asset", {
        "id": "r2",
        "name": source_path.name,
        "src": source_path.as_uri(),
        "start": "0s",
        "duration": _seconds(duration),
        "hasVideo": "1",
        "hasAudio": "1",
        "format": "r2",
    })
    ET.SubElement(asset, "media-rep", {
        "kind": "original-media",
        "src": source_path.as_uri(),
    })

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "ShortForge"})
    project = ET.SubElement(event, "project", {"name": job.get("filename", "ShortForge Project")})
    total = sum(
        max(0.0, float(clip.get("edit_settings", {}).get("end", clip["end"]))
            - float(clip.get("edit_settings", {}).get("start", clip["start"])))
        for clip in clips
    )
    sequence = ET.SubElement(project, "sequence", {
        "format": "r1",
        "duration": _seconds(total),
        "tcStart": "0s",
        "tcFormat": "NDF",
        "audioLayout": "stereo",
        "audioRate": "48k",
    })
    spine = ET.SubElement(sequence, "spine")
    offset = 0.0
    for index, clip in enumerate(clips, start=1):
        settings = clip.get("edit_settings", {})
        clip_start = float(settings.get("start", clip["start"]))
        clip_end = float(settings.get("end", clip["end"]))
        clip_duration = clip_end - clip_start
        if clip_duration <= 0:
            continue
        ET.SubElement(spine, "asset-clip", {
            "name": str(clip.get("title") or f"Highlight {index}")[:100],
            "ref": "r2",
            "offset": _seconds(offset),
            "start": _seconds(clip_start),
            "duration": _seconds(clip_duration),
        })
        offset += clip_duration

    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
