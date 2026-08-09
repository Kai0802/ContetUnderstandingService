"""ffprobe / ffmpeg wrappers: media metadata and downscaled frame sampling."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

EXTRACTOR_VERSION = "1.0.0"


class DecodeError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProbeResult:
    duration_sec: float
    width: int
    height: int
    fps: float
    codec: str
    container: str


def _parse_rate(value: str | None) -> float:
    if not value or "/" not in value:
        return 0.0
    num, den = value.split("/", 1)
    try:
        num_f, den_f = float(num), float(den)
    except ValueError:
        return 0.0
    return num_f / den_f if den_f else 0.0


def _aspect_ratio(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "unknown"
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def aspect_ratio(width: int, height: int) -> str:
    return _aspect_ratio(width, height)


def probe(path: Path) -> ProbeResult:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,codec_name:format=duration,format_name",
        "-of",
        "json",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise DecodeError(f"ffprobe failed: {proc.stderr.strip()[:300]}")

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise DecodeError(f"ffprobe returned unparseable output: {exc}") from exc

    streams = data.get("streams") or []
    if not streams:
        raise DecodeError("no video stream found")
    stream = streams[0]
    fmt = data.get("format") or {}

    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        raise DecodeError("container reports no duration") from None

    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise DecodeError("video stream reports no dimensions")

    return ProbeResult(
        duration_sec=duration,
        width=width,
        height=height,
        fps=_parse_rate(stream.get("avg_frame_rate")),
        codec=str(stream.get("codec_name") or "unknown"),
        container=str(fmt.get("format_name") or "unknown"),
    )


def sample_frames(
    path: Path, sample_fps: float, width: int, height: int
) -> np.ndarray:
    """Decode to a fixed-rate stack of downscaled RGB frames.

    Piped as raw video rather than written to disk: at this resolution a 90s ad
    is under 10 MB, and nothing downstream needs the pixels once the histograms
    are computed. Keyframes get persisted to the blob store when an extractor
    that reads full-resolution frames (OCR) lands.

    RGB rather than grayscale on purpose. Luma alone cannot see a cut between
    two colours of equal brightness - pure red and mid green differ by one point
    of luma out of 255 - and that is an ordinary hard cut, not a contrived one.

    Returns an (n_frames, height, width, 3) uint8 array.
    """
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(path),
        "-vf",
        f"fps={sample_fps},scale={width}:{height},format=rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise DecodeError(f"ffmpeg decode failed: {proc.stderr.decode()[:300]}")

    frame_bytes = width * height * 3
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames == 0:
        raise DecodeError("decoded zero frames")

    return np.frombuffer(
        proc.stdout[: n_frames * frame_bytes], dtype=np.uint8
    ).reshape(n_frames, height, width, 3)
