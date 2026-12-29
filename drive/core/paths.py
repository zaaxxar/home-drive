"""Turns a path typed or sent by a browser into a safe place on disk.

Every path is relative to the files folder and uses forward slashes, like
"Mom/Trips/beach.jpg". Nothing outside the files folder can ever be reached.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from . import config
from .errors import DriveError, NotFound

_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)
}
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_SYSTEM_FILES = {
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
    "$recycle.bin",
    "system volume information",
    ".spotlight-v100",
    ".fseventsd",
    ".trashes",
    ".temporaryitems",
    "lost+found",
}


def is_system_file(name: str) -> bool:
    low = name.lower()
    return low in _SYSTEM_FILES or low.startswith(("._", ".trash-"))


def split(rel: str) -> list[str]:
    """Check a path to something that should already exist."""
    if not rel:
        return []
    parts = rel.split("/")
    for part in parts:
        if part in ("", ".", "..") or "\\" in part or "\x00" in part:
            raise NotFound("That file or folder doesn't exist.")
        if os.name == "nt" and (":" in part or part != part.rstrip(". ")):
            raise NotFound("That file or folder doesn't exist.")
    return parts


def top(rel: str) -> str:
    """The top-level folder a path lives in. Access is decided by this alone."""
    parts = split(rel)
    if not parts:
        raise DriveError("Open a folder first.")
    return parts[0]


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def locate(rel: str) -> Path:
    """Path on disk, without checking that it exists. Refuses links that lead away."""
    here = config.FILES
    for part in split(rel):
        here = here / part
        if is_link(here):
            raise NotFound("That file or folder doesn't exist.")
    return here


def existing(rel: str) -> Path:
    path = locate(rel)
    if not path.exists():
        raise NotFound("That file or folder doesn't exist any more.")
    return path


def check_name(name: str) -> str:
    """Validate a name a person typed. Works on Windows, Mac and Linux alike."""
    name = unicodedata.normalize("NFC", name).strip()
    if not name:
        raise DriveError("Type a name first.")
    if _ILLEGAL.search(name):
        raise DriveError('Names can\'t contain  < > : " / \\ | ? *')
    if name.endswith(".") or name.startswith(".."):
        raise DriveError("Names can't start with two dots or end with a dot.")
    if name.split(".")[0].strip().lower() in _WINDOWS_RESERVED or is_system_file(name):
        raise DriveError(f'"{name}" is reserved by the computer. Pick another name.')
    if len(name.encode()) > 240:
        raise DriveError("That name is too long.")
    return name


def tidy_name(name: str) -> str:
    """Make a name from someone's phone or computer safe, instead of refusing it."""
    name = unicodedata.normalize("NFC", name)
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    name = re.sub(r"^\.\.+", "", name)
    if name.split(".")[0].strip().lower() in _WINDOWS_RESERVED or is_system_file(name):
        name = "_" + name
    stem, dot, ext = name.rpartition(".")
    if len(name.encode()) > 240:
        keep = 239 - len(ext.encode()) if dot and len(ext) < 12 else 240
        base = (stem if dot and len(ext) < 12 else name).encode()[:keep]
        name = base.decode(errors="ignore") + (f".{ext}" if dot and len(ext) < 12 else "")
    return name or "Untitled"


def free_name(folder: Path, name: str) -> Path:
    """Never overwrite: "beach.jpg" becomes "beach (1).jpg" when it's taken."""
    target = folder / name
    if not os.path.lexists(target):
        return target
    stem, ext = os.path.splitext(name)
    n = 1
    while os.path.lexists(target := folder / f"{stem} ({n}){ext}"):
        n += 1
    return target
