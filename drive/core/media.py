"""Small pictures for the file grid, and viewable versions of iPhone photos."""

from __future__ import annotations

import hashlib
import os
import subprocess
import threading
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from . import config

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 250_000_000

THUMB, LARGE = 480, 2400
CACHE_LIMIT = 4 * 1024**3
_busy = threading.Semaphore(2)

# Formats most browsers can't show, so a JPEG version is made for viewing.
NEEDS_CONVERTING = {".heic", ".heif", ".tif", ".tiff"}


def _cached(source: Path, size: int) -> Path:
    info = source.stat()
    key = f"{source}|{info.st_mtime_ns}|{info.st_size}|{size}"
    digest = hashlib.sha256(key.encode()).hexdigest()
    return config.CACHE / digest[:2] / f"{digest}.jpg"


def picture(source: Path, kind: str, size: int = THUMB) -> Path | None:
    """Path of a JPEG no bigger than `size`, or None when one can't be made."""
    target = _cached(source, size)
    failed = target.with_suffix(".none")
    if target.exists():
        return target
    if failed.exists():
        return None
    with _busy:
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(f".{threading.get_ident()}.tmp")
        try:
            if kind == "video":
                _video_frame(source, temp, size)
            else:
                _shrink(source, temp, size)
            os.replace(temp, target)
            return target
        except Exception:  # damaged or unsupported file: show an icon instead
            temp.unlink(missing_ok=True)
            failed.touch()
            return None


def _shrink(source: Path, target: Path, size: int) -> None:
    with Image.open(source) as image:
        image.draft("RGB", (size * 2, size * 2))
        image = ImageOps.exif_transpose(image)
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        profile = image.info.get("icc_profile")
        if image.mode in ("RGBA", "LA", "P", "PA"):
            image = image.convert("RGBA")
            flat = Image.new("RGB", image.size, "white")
            flat.paste(image, mask=image.getchannel("A"))
            image = flat
        elif image.mode != "RGB":
            image, profile = image.convert("RGB"), None
        image.save(target, "JPEG", quality=82, icc_profile=profile)


def _video_frame(source: Path, target: Path, size: int) -> None:
    import imageio_ffmpeg

    program = imageio_ffmpeg.get_ffmpeg_exe()
    scale = f"scale='min({size},iw)':'min({size},ih)':force_original_aspect_ratio=decrease"
    for start in ("1", "0"):  # very short clips have nothing at one second
        subprocess.run(
            [program, "-v", "error", "-nostdin", "-protocol_whitelist", "file", "-ss", start]
            + ["-i", f"file:{source}", "-frames:v", "1", "-vf", scale]
            + ["-f", "mjpeg", "-q:v", "4", "-y", str(target)],
            check=True,
            timeout=40,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        if target.exists() and target.stat().st_size:
            return
    raise ValueError("no picture in this video")


def trim_cache() -> None:
    found = [(p.stat().st_mtime, p.stat().st_size, p) for p in config.CACHE.glob("*/*")]
    total = sum(size for _, size, _ in found)
    for _, size, path in sorted(found, key=lambda f: f[0]):
        if total <= CACHE_LIMIT:
            break
        path.unlink(missing_ok=True)
        total -= size
