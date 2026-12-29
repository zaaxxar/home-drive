"""Browsing and changing files. Every function checks the person's access itself."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import threading
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import config, db, mirror, paths
from .auth import User, require_admin
from .errors import DriveError, NotAllowed, NotFound

# One change at a time, so two people can't race for the same name.
change_lock = threading.RLock()

COLORS = 8

KINDS = {
    "image": "jpg jpeg png gif webp bmp heic heif tif tiff avif",
    "video": "mp4 m4v mov webm mkv avi 3gp mpg mpeg",
    "audio": "mp3 m4a wav ogg oga flac aac opus",
    "pdf": "pdf",
    "text": "txt md csv log json xml yaml yml ini srt",
    "doc": "doc docx odt rtf pages",
    "sheet": "xls xlsx ods numbers",
    "slides": "ppt pptx odp key",
    "archive": "zip rar 7z tar gz",
}
KIND_OF = {ext: kind for kind, exts in KINDS.items() for ext in exts.split()}


def kind_of(name: str) -> str:
    return KIND_OF.get(name.rpartition(".")[2].lower(), "other") if "." in name else "other"


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    kind: str  # "folder" or a value from KINDS
    size: int
    modified: float


def _entry(item: os.DirEntry, parent: str) -> Entry | None:
    try:
        if item.is_symlink() or item.is_junction() or paths.is_system_file(item.name):
            return None
        info = item.stat(follow_symlinks=False)
    except OSError:
        return None
    is_dir = stat.S_ISDIR(info.st_mode)
    if not is_dir and not stat.S_ISREG(info.st_mode):
        return None
    if "\\" in item.name:
        return None
    path = f"{parent}/{item.name}" if parent else item.name
    return Entry(
        item.name,
        path,
        "folder" if is_dir else kind_of(item.name),
        0 if is_dir else info.st_size,
        info.st_mtime,
    )


def _scan(rel: str) -> list[Entry]:
    folder = paths.existing(rel)
    if not folder.is_dir():
        raise NotFound("That's a file, not a folder.")
    with os.scandir(folder) as items:
        return [e for item in items if (e := _entry(item, rel))]


def _need(user: User, rel: str, *, read: bool = False, write: bool = False) -> str:
    """Check access and return the top-level folder."""
    folder = paths.top(rel)
    can_read, can_write = user.access(folder)
    if not (can_read or can_write):
        # Same answer as a missing folder, so names of private folders don't leak.
        raise NotFound("That file or folder doesn't exist.")
    if read and not can_read:
        raise NotAllowed(f"You can add files to {folder}, but not see what's in it.")
    if write and not can_write:
        raise NotAllowed(f"You can view {folder}, but not change it.")
    return folder


def _need_inside(rel: str) -> None:
    if len(paths.split(rel)) < 2:
        raise NotAllowed("Only an admin can change the main folders.")


# Top-level folders --------------------------------------------------------


@dataclass(frozen=True)
class Place:
    name: str
    color: int
    can_read: bool
    can_write: bool


def places(user: User) -> list[Place]:
    """The top-level folders this person may use. Folders made outside the app
    show up for admins right away, and for others once an admin gives access."""
    colors = {r["name"]: r["color"] for r in db.query("SELECT * FROM folders")}
    names = sorted((e.name for e in _scan("") if e.kind == "folder"), key=str.lower)
    new = [n for n in names if n not in colors]
    if new:
        with db.connect() as con:
            used = [colors[n] for n in names if n in colors]
            for name in new:
                color = min(range(COLORS), key=lambda c: (used.count(c), c))
                used.append(color)
                colors[name] = color
                con.execute("INSERT OR IGNORE INTO folders VALUES (?, ?)", (name, color))
    allowed = None if user.is_admin else user.access_map()
    found = []
    for name in names:
        read, write = (True, True) if allowed is None else allowed.get(name, (False, False))
        if read or write:
            found.append(Place(name, colors[name], read, write))
    return found


def _rename_place_records(old: str, new: str) -> None:
    with db.connect() as con:
        for table, column in (("folders", "name"), ("access", "folder")):
            con.execute(f"DELETE FROM {table} WHERE {column} = ?", (new,))
            con.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (new, old))


# Browsing -----------------------------------------------------------------


def list_folder(user: User, rel: str) -> list[Entry]:
    _need(user, rel, read=True)
    return _scan(rel)


def readable_file(user: User, rel: str) -> Path:
    _need(user, rel, read=True)
    path = paths.existing(rel)
    if not path.is_file():
        raise NotFound("That's a folder, not a file.")
    return path


def _walk(rel: str) -> Iterator[Entry]:
    todo = [rel]
    while todo:
        try:
            entries = _scan(todo.pop())
        except (DriveError, OSError):
            continue
        for entry in entries:
            yield entry
            if entry.kind == "folder":
                todo.append(entry.path)


def search(user: User, text: str, limit: int = 300) -> tuple[list[Entry], bool]:
    """Match names in every folder this person can see. Returns (matches, cut short)."""
    words = text.lower().split()
    found: list[Entry] = []
    if not words:
        return found, False
    for place in places(user):
        if not place.can_read:
            continue
        for entry in _walk(place.name):
            if all(w in entry.name.lower() for w in words):
                if len(found) >= limit:
                    return found, True
                found.append(entry)
    return found, False


def newest_pictures(rel: str, count: int = 3, look_at: int = 600) -> list[Entry]:
    """A few recent pictures to show peeking out of a folder on the home page."""
    pictures = []
    for n, entry in enumerate(_walk(rel)):
        if n >= look_at:
            break
        if entry.kind in ("image", "video"):
            pictures.append(entry)
    return sorted(pictures, key=lambda e: e.modified, reverse=True)[:count]


def tree_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return total


# Changing -----------------------------------------------------------------


def make_folder(user: User, parent: str, name: str) -> str:
    name = paths.check_name(name)
    if parent:
        _need(user, parent, read=True, write=True)
    elif not user.is_admin:
        raise NotAllowed("Only an admin can add a main folder.")
    rel = f"{parent}/{name}" if parent else name
    with change_lock:
        folder = paths.existing(parent) if parent else config.FILES
        target = folder / name
        if os.path.lexists(target):
            raise DriveError(f'There\'s already something called "{name}" here.')
        if not parent:
            # A new folder never inherits access from an old one with the same name.
            with db.connect() as con:
                con.execute("DELETE FROM access WHERE folder = ?", (name,))
        target.mkdir()
    db.log(user.name, "folder_added", rel)
    mirror.nudge()
    return rel


def rename(user: User, rel: str, name: str) -> str:
    name = paths.check_name(name)
    parts = paths.split(rel)
    _need(user, rel, read=True, write=True)
    if len(parts) == 1:
        require_admin(user)
    new_rel = "/".join([*parts[:-1], name])
    if new_rel == rel:
        return rel
    with change_lock:
        source = paths.existing(rel)
        target = source.with_name(name)
        # On Windows and Mac "mom" and "Mom" are the same file; allow that rename.
        if os.path.lexists(target) and not target.samefile(source):
            raise DriveError(f'There\'s already something called "{name}" here.')
        os.rename(source, target)
        if len(parts) == 1:
            _rename_place_records(rel, name)
    db.log(user.name, "renamed", rel, name)
    mirror.nudge()
    return new_rel


def _outermost(items: list[str]) -> list[str]:
    """Drop anything that sits inside another chosen folder; it goes along anyway."""
    chosen = set(items)
    return [
        rel
        for rel in dict.fromkeys(items)
        if not any(rel[:i] in chosen for i, c in enumerate(rel) if c == "/")
    ]


def move(user: User, items: list[str], destination: str) -> int:
    """Move files and folders. Checks everything before touching anything."""
    items = _outermost(items)
    _need(user, destination, write=True)
    for rel in items:
        _need(user, rel, read=True, write=True)
        _need_inside(rel)
        if destination == rel or destination.startswith(rel + "/"):
            raise DriveError("A folder can't be moved into itself.")
    moved = 0
    with change_lock:
        folder = paths.existing(destination)
        if not folder.is_dir():
            raise DriveError("Pick a folder to move to.")
        for rel in items:
            if rel.rpartition("/")[0] == destination:
                continue
            source = paths.existing(rel)
            shutil.move(source, paths.free_name(folder, source.name))
            db.log(user.name, "moved", rel, destination)
            moved += 1
    mirror.nudge()
    return moved


# Trash --------------------------------------------------------------------


@dataclass(frozen=True)
class Trashed:
    id: str
    name: str
    origin: str
    is_dir: bool
    size: int
    deleted_by: str
    deleted: float


def delete(user: User, items: list[str]) -> int:
    """Move things to the trash. Nothing is erased here."""
    items = _outermost(items)
    for rel in items:
        _need(user, rel, read=True, write=True)
        if len(paths.split(rel)) == 1:
            require_admin(user)
    for rel in items:
        with change_lock:
            source = paths.existing(rel)
            is_dir, size = source.is_dir(), tree_size(source)
            trash_id = secrets.token_hex(8)
            access = []
            if "/" not in rel:
                access = [
                    [r["user_id"], r["can_read"], r["can_write"]]
                    for r in db.query("SELECT * FROM access WHERE folder = ?", rel)
                ]
            holder = config.TRASH / trash_id
            holder.mkdir()
            with db.connect() as con:
                # Recorded first: a crash can leave a stray record, never a lost file.
                con.execute(
                    "INSERT INTO trash VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        trash_id,
                        rel,
                        source.name,
                        int(is_dir),
                        size,
                        json.dumps(access),
                        user.name,
                        time.time(),
                    ),
                )
            try:
                shutil.move(source, holder / source.name)
            except OSError as err:
                with db.connect() as con:
                    con.execute("DELETE FROM trash WHERE id = ?", (trash_id,))
                shutil.rmtree(holder, ignore_errors=True)
                raise DriveError(
                    f'"{source.name}" is open in another program. Close it and try again.'
                ) from err
            if "/" not in rel:
                with db.connect() as con:
                    con.execute("DELETE FROM access WHERE folder = ?", (rel,))
        db.log(user.name, "deleted", rel)
    mirror.nudge()
    return len(items)


def _can_restore(user: User, origin: str) -> bool:
    if user.is_admin:
        return True
    return "/" in origin and user.access(paths.top(origin)) == (True, True)


def list_trash(user: User) -> list[Trashed]:
    rows = db.query("SELECT * FROM trash ORDER BY deleted DESC")
    return [
        Trashed(
            r["id"],
            r["name"],
            r["origin"],
            bool(r["is_dir"]),
            r["size"],
            r["deleted_by"],
            r["deleted"],
        )
        for r in rows
        if _can_restore(user, r["origin"])
    ]


def restore(user: User, trash_id: str) -> str:
    """Put something back where it was, recreating folders if they're gone."""
    with change_lock:
        row = db.one("SELECT * FROM trash WHERE id = ?", trash_id)
        if not row or not _can_restore(user, row["origin"]):
            raise NotFound("That's no longer in the trash.")
        source = config.TRASH / row["id"] / row["name"]
        if not source.exists():
            raise NotFound("That's no longer in the trash.")
        parts = paths.split(row["origin"])
        folder = config.FILES
        for depth, part in enumerate(parts[:-1], start=1):
            folder = paths.locate("/".join(parts[:depth]))
            if os.path.lexists(folder) and not folder.is_dir():
                raise DriveError(f'"{part}" is a file now, so there\'s nowhere to put this back.')
            folder.mkdir(exist_ok=True)
        target = paths.free_name(folder, row["name"])
        shutil.move(source, target)
        shutil.rmtree(config.TRASH / row["id"], ignore_errors=True)
        with db.connect() as con:
            con.execute("DELETE FROM trash WHERE id = ?", (trash_id,))
            for user_id, read, write in json.loads(row["access"]):
                con.execute(
                    "INSERT OR IGNORE INTO access SELECT id, ?, ?, ? FROM users WHERE id = ?",
                    (target.name, read, write, user_id),
                )
    back = "/".join([*parts[:-1], target.name])
    db.log(user.name, "restored", back)
    mirror.nudge()
    return back


def erase(user: User, trash_ids: list[str] | None = None) -> int:
    """Permanently erase from the trash. Admins only. None means everything."""
    require_admin(user)
    rows = db.query("SELECT id, origin FROM trash")
    chosen = [r for r in rows if trash_ids is None or r["id"] in trash_ids]
    for row in chosen:
        _erase(row["id"])
    if chosen:
        what = chosen[0]["origin"] if len(chosen) == 1 else f"{len(chosen)} items"
        db.log(user.name, "erased", what)
    return len(chosen)


def _erase(trash_id: str) -> None:
    with change_lock:
        shutil.rmtree(config.TRASH / trash_id, ignore_errors=True)
        with db.connect() as con:
            con.execute("DELETE FROM trash WHERE id = ?", (trash_id,))


def erase_old_trash() -> None:
    cutoff = time.time() - config.TRASH_DAYS * 86400
    for row in db.query("SELECT id FROM trash WHERE deleted < ?", cutoff):
        _erase(row["id"])


# Downloading several things at once ---------------------------------------


class _Pipe:
    """Lets zipfile write to memory that is handed to the browser piece by piece."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def write(self, data) -> int:
        self.parts.append(bytes(data))
        return len(data)

    def flush(self) -> None: ...

    def take(self) -> bytes:
        data = b"".join(self.parts)
        self.parts.clear()
        return data


def zip_items(user: User, items: list[str]) -> Iterator[bytes]:
    """Check access now, then return a generator that builds the zip while it downloads."""
    if not items:
        raise DriveError("Pick something to download first.")
    chosen: list[tuple[str, Path]] = []
    for rel in items:
        _need(user, rel, read=True)
        chosen.append((rel, paths.existing(rel)))

    def files() -> Iterator[tuple[Path, str]]:
        for rel, path in chosen:
            base = rel.rpartition("/")[0]
            if path.is_file():
                yield path, path.name
                continue
            for entry in _walk(rel):
                if entry.kind != "folder":
                    inside = entry.path[len(base) + 1 :] if base else entry.path
                    yield config.FILES / entry.path, inside

    def build() -> Iterator[bytes]:
        pipe = _Pipe()
        used: set[str] = set()
        with zipfile.ZipFile(pipe, "w") as archive:
            for path, name in files():
                try:
                    source = open(path, "rb")  # noqa: SIM115
                except OSError:
                    continue
                # Two folders can both hold an IMG_0001.jpg; keep both in the zip.
                stem, ext = os.path.splitext(name)
                n = 0
                while name.lower() in used:
                    n += 1
                    name = f"{stem} ({n}){ext}"
                used.add(name.lower())
                with source:
                    info = os.fstat(source.fileno())
                    when = max(time.localtime(info.st_mtime)[:6], (1980, 1, 1, 0, 0, 0))
                    header = zipfile.ZipInfo(name, when)
                    header.external_attr = 0o644 << 16
                    # Level 0: photos and videos don't shrink, so don't spend time trying.
                    # (Plain "stored" entries of unknown length confuse some unzip tools.)
                    header.compress_type = zipfile.ZIP_DEFLATED
                    header._compresslevel = 0
                    big = info.st_size > 2**31 - 2**20
                    with archive.open(header, "w", force_zip64=big) as out:
                        while chunk := source.read(1024 * 1024):
                            out.write(chunk)
                            yield pipe.take()
        yield pipe.take()

    return build()
