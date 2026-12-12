"""Turn an ad's media into Anthropic content blocks: images, or timestamped video frames.

media_path may hold several newline-separated files (carousels). Frames and resized
images are cached under runs/media_cache/ so each file is processed once.
"""

from __future__ import annotations

import base64
import hashlib
import subprocess
from pathlib import Path
from typing import Any

from config import DATA_DIR, RUNS_DIR

CACHE_DIR = RUNS_DIR / "media_cache"
MAX_FRAMES = 12
FRAME_WIDTH = 384
IMAGE_MAX_WIDTH = 768


def _image_block(path: Path) -> dict[str, Any]:
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True)


def _cache_dir(path: Path) -> Path:
    key = hashlib.sha1(str(path).encode()).hexdigest()[:12]
    target = CACHE_DIR / f"{path.stem[:40]}-{key}"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out or 0)


def _video_blocks(path: Path) -> list[dict[str, Any]]:
    duration = _duration(path)
    step = max(1.0, duration / MAX_FRAMES)
    blocks: list[dict[str, Any]] = [{"type": "text", "text": f"Video {path.name}: {duration:.1f}s, "
                                     f"one frame every {step:.1f}s (timestamps from the start of the video)."}]
    cache, t = _cache_dir(path), 0.0
    while t < duration and len(blocks) < 2 * MAX_FRAMES + 1:
        frame = cache / f"frame_{t:07.2f}.jpg"
        if not frame.exists():
            try:
                _ffmpeg(["-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2",
                         str(frame)])
            except subprocess.CalledProcessError:
                pass  # some ffmpeg builds exit non-zero at the very end of a video; that frame is skipped
        if frame.exists():  # seeking to the very end can yield no frame
            whole = int(t)
            blocks += [{"type": "text", "text": f"Frame at {whole // 60:02d}:{whole % 60:02d}"}, _image_block(frame)]
        t += step
    return blocks


def _still_blocks(path: Path, index: int, total: int) -> list[dict[str, Any]]:
    resized = _cache_dir(path) / "image.jpg"
    if not resized.exists():
        _ffmpeg(["-i", str(path), "-vf", f"scale='min({IMAGE_MAX_WIDTH},iw)':-2", str(resized)])
    label = f"Image {path.name}" + (f" (card {index} of {total})" if total > 1 else "")
    return [{"type": "text", "text": label}, _image_block(resized)]


def creative_blocks(media_path: str) -> list[dict[str, Any]]:
    paths = [p.strip() for p in (media_path or "").splitlines() if p.strip()]
    blocks: list[dict[str, Any]] = []
    for index, rel in enumerate(paths, start=1):
        full = DATA_DIR / rel
        if not full.exists():
            blocks.append({"type": "text", "text": f"Media file missing: {rel}"})
        elif full.suffix.lower() == ".mp4":
            blocks += _video_blocks(full)
        else:
            blocks += _still_blocks(full, index, len(paths))
    return blocks
