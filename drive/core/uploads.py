"""Uploads that survive a dropped Wi-Fi connection.

A file is sent in pieces and collected in the partial folder. If anything breaks, the
browser asks how much arrived and carries on from there. The finished file appears in
its folder in one step, so nobody ever sees half a video.
"""

from __future__ import annotations

import errno
import os
import secrets
import shutil
import time
from pathlib import Path

from . import config, db, files, mirror, paths
from .auth import User
from .errors import DiskFull, DriveError, NotFound


def _part(upload_id: str) -> Path:
    return config.PARTIAL / f"{upload_id}.part"


def _received(upload_id: str) -> int:
    try:
        return _part(upload_id).stat().st_size
    except FileNotFoundError:
        return 0


def _check(user: User, folder: str) -> None:
    files._need(user, folder, write=True)
    if not paths.existing(folder).is_dir():
        raise NotFound("That folder doesn't exist any more.")


def begin(user: User, folder: str, relpath: str, size: int, modified: float) -> dict:
    """Start an upload, or pick up the same file where it stopped earlier."""
    _check(user, folder)
    if not 0 <= size < 2**50:
        raise DriveError("That file size doesn't look right.")
    pieces = [paths.tidy_name(p) for p in relpath.split("/") if p not in ("", ".", "..")]
    if not pieces or len(pieces) > 40:
        raise DriveError("That file has no usable name.")
    relpath = "/".join(pieces)

    row = db.one(
        "SELECT id FROM uploads WHERE user_id = ? AND folder = ? AND relpath = ? "
        "AND size = ? AND modified = ?",
        user.id,
        folder,
        relpath,
        size,
        modified,
    )
    received = _received(row["id"]) if row else 0
    if size - received > shutil.disk_usage(config.PARTIAL).free - config.RESERVE_BYTES:
        raise DiskFull("There isn't enough space left on the drive for this file.")
    if row:
        return {"id": row["id"], "received": received}

    upload_id = secrets.token_hex(16)
    with db.connect() as con:
        con.execute(
            "INSERT INTO uploads VALUES (?, ?, ?, ?, ?, ?, ?)",
            (upload_id, user.id, folder, relpath, size, modified, time.time()),
        )
    _part(upload_id).touch()
    return {"id": upload_id, "received": 0}


def find(user: User, upload_id: str) -> dict:
    row = db.one("SELECT * FROM uploads WHERE id = ? AND user_id = ?", upload_id, user.id)
    if not row:
        raise NotFound("That upload has expired. Add the file again.")
    return dict(row)


def status(user: User, upload_id: str) -> dict:
    find(user, upload_id)
    return {"id": upload_id, "received": _received(upload_id)}


class Writer:
    """Appends one piece. Whatever arrives before a disconnect is kept."""

    def __init__(self, user: User, upload_id: str, offset: int) -> None:
        self.upload = find(user, upload_id)
        _check(user, self.upload["folder"])
        self.received = _received(upload_id)
        if offset != self.received:
            raise OffsetMismatch(self.received)
        self._file = open(_part(upload_id), "ab")  # noqa: SIM115

    def write(self, data: bytes) -> None:
        if self.received + len(data) > self.upload["size"]:
            raise DriveError("The file changed while it was uploading. Add it again.")
        try:
            self._file.write(data)
            self._file.flush()
        except OSError as err:
            if err.errno == errno.ENOSPC:
                raise DiskFull("The drive is full.") from err
            raise
        self.received += len(data)

    def close(self) -> None:
        self._file.close()
        with db.connect() as con:
            con.execute(
                "UPDATE uploads SET touched = ? WHERE id = ?", (time.time(), self.upload["id"])
            )


class OffsetMismatch(DriveError):
    status = 409

    def __init__(self, received: int) -> None:
        super().__init__("Out of step, retrying.")
        self.received = received


def finish(user: User, upload_id: str) -> str:
    """Move a complete upload into its folder. Returns the name it ended up with."""
    upload = find(user, upload_id)
    if _received(upload_id) != upload["size"]:
        raise DriveError("The upload isn't complete yet.")
    _check(user, upload["folder"])
    part = _part(upload_id)
    with open(part, "rb+") as handle:
        os.fsync(handle.fileno())
    if upload["modified"] > 0:
        os.utime(part, (time.time(), upload["modified"]))
    *folders, name = upload["relpath"].split("/")
    with files.change_lock:
        rel = upload["folder"]
        for piece in folders:
            rel = f"{rel}/{piece}"
            folder = paths.locate(rel)
            if folder.exists() and not folder.is_dir():
                raise DriveError(f'"{piece}" is already a file here, so it can\'t be a folder.')
            folder.mkdir(exist_ok=True)
        target = paths.free_name(paths.existing(rel), name)
        shutil.move(part, target)
        with db.connect() as con:
            con.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
    db.log(user.name, "uploaded", upload["folder"], target.name, group=True)
    mirror.nudge()
    return target.name


def cancel(user: User, upload_id: str) -> None:
    find(user, upload_id)
    _drop(upload_id)


def _drop(upload_id: str) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
    try:
        _part(upload_id).unlink(missing_ok=True)
    except OSError:
        pass  # still open on Windows; the daily tidy removes it


def drop_old() -> None:
    cutoff = time.time() - config.UPLOAD_KEEP_DAYS * 86400
    for row in db.query("SELECT id FROM uploads WHERE touched < ?", cutoff):
        _drop(row["id"])
    known = {r["id"] for r in db.query("SELECT id FROM uploads")}
    for part in config.PARTIAL.glob("*.part"):
        if part.stem not in known and part.stat().st_mtime < cutoff:
            part.unlink(missing_ok=True)
