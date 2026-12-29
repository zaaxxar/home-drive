"""Keeps a second copy of every file on another drive.

On the backup drive:
    home-drive-backup/files/      an exact copy, readable without this app
    home-drive-backup/removed/    things deleted or replaced here, kept for 30 days
    home-drive-backup/app/        accounts, permissions, name and logo

It never writes to a drive it doesn't recognise, and it stops and asks when a huge part
of the files disappears at once, because that usually means a broken disk.
"""

from __future__ import annotations

import filecmp
import logging
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import config, db, paths
from .errors import DriveError

log = logging.getLogger("drive.mirror")

FOLDER = "home-drive-backup"
MARKER = ".backup-id"
KEEP_REMOVED_DAYS = 30
EVERY = 3600  # full check at least this often
SETTLE = 45  # wait this long after a change, so bursts are copied together

_wake = threading.Event()
_run_lock = threading.Lock()
status = {"state": "off", "message": "", "last": 0.0}


def nudge() -> None:
    """Something changed; copy it soon."""
    _wake.set()


def location() -> str:
    return db.get_setting("mirror_path")


def configure(path_text: str) -> None:
    """Turn the backup on (or off with an empty path)."""
    path_text = path_text.strip().strip('"')
    if not path_text:
        db.set_setting("mirror_path", "")
        status.update(state="off", message="", last=0.0)
        return
    root = Path(path_text).expanduser()
    if not root.is_absolute():
        raise DriveError("Type the full path, like E:\\ or /media/backup.")
    if not root.is_dir():
        raise DriveError("That folder isn't on this machine. Check the path and plug the drive in.")
    root = root.resolve()
    if root.is_relative_to(config.DATA) or config.DATA.is_relative_to(root / FOLDER):
        raise DriveError("Pick a folder outside this app's own data folder.")
    home = root / FOLDER
    mine = db.get_setting("instance_id")
    marker = home / MARKER
    if marker.exists() and marker.read_text().strip() != mine:
        raise DriveError(
            "That drive already holds a backup from a different setup. Rename its "
            f"{FOLDER} folder first so nothing gets mixed up."
        )
    try:
        (home / "files").mkdir(parents=True, exist_ok=True)
        marker.write_text(mine)
    except OSError as err:
        raise DriveError("This app isn't allowed to write there.") from err
    db.set_setting("mirror_path", str(root))
    status.update(state="waiting", message="", last=0.0)
    nudge()


def same_disk() -> bool:
    """True when the backup sits on the same disk as the files, which protects little."""
    where = location()
    try:
        return bool(where) and os.stat(where).st_dev == os.stat(config.FILES).st_dev
    except OSError:
        return False


def _scan(root: Path) -> tuple[dict[str, os.stat_result], set[str]]:
    found: dict[str, os.stat_result] = {}
    folders: set[str] = set()

    def stop(err: OSError):
        raise err  # an unreadable folder must never look like a deleted one

    for here, dirs, names in os.walk(root, onerror=stop):
        base = Path(here)
        dirs[:] = [
            d for d in dirs if not paths.is_system_file(d) and not paths.is_link(base / d)
        ]
        rel = base.relative_to(root).as_posix()
        prefix = "" if rel == "." else rel + "/"
        folders.update(prefix + d for d in dirs)
        for name in names:
            if paths.is_system_file(name) or name.endswith(".copying"):
                continue
            full = base / name
            if full.is_symlink():
                continue
            try:
                found[prefix + name] = full.stat()
            except FileNotFoundError:
                continue
    return found, folders


def _same(a: os.stat_result, b: os.stat_result) -> bool:
    # Some USB drives store times only to the nearest two seconds.
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= 2


def _match_letter_case(root: Path, wanted: set[str], have: set[str]) -> bool:
    """Follow a "mom" to "Mom" rename on drives that treat the two as the same folder."""
    right = {rel.lower(): rel for rel in wanted}
    changed = False
    for old in sorted(have - wanted, key=len, reverse=True):
        new = right.get(old.lower())
        if not new or new in have or not (root / new).exists():
            continue
        if old.rpartition("/")[2] == new.rpartition("/")[2]:
            continue  # only a parent folder differs; it gets its own turn
        temp = (root / old).with_name(f"{MARKER}-case")
        os.rename(root / old, temp)
        os.rename(temp, (root / old).with_name(new.rpartition("/")[2]))
        changed = True
    return changed


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name[:200] + ".copying")
    shutil.copy2(source, temp)
    if temp.stat().st_size != source.stat().st_size:
        temp.unlink(missing_ok=True)
        raise OSError(f"{source.name} changed while it was being copied")
    os.replace(temp, target)


def _set_aside(home: Path, rel: str) -> None:
    target = home / "removed" / time.strftime("%Y-%m-%d") / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(home / "files" / rel, paths.free_name(target.parent, target.name))


def run(allow_big_removal: bool = False) -> None:
    """Bring the backup up to date. Problems end up in `status`, not in a crash."""
    where = location()
    if not where:
        status.update(state="off", message="")
        return
    with _run_lock:
        try:
            _run(Path(where) / FOLDER, allow_big_removal)
        except OSError as err:
            log.warning("Backup failed: %s", err)
            full = getattr(err, "errno", None) == 28
            status.update(
                state="problem",
                message="The backup drive is full." if full else f"The last backup stopped: {err}",
            )


def _run(home: Path, allow_big_removal: bool) -> None:
    marker = home / MARKER
    if not marker.exists() or marker.read_text().strip() != db.get_setting("instance_id"):
        status.update(state="missing", message="The backup drive isn't connected.")
        return
    status.update(state="copying", message="")
    copy_root = home / "files"
    copy_root.mkdir(exist_ok=True)
    here, here_folders = _scan(config.FILES)
    there, there_folders = _scan(copy_root)
    if _match_letter_case(copy_root, here_folders, there_folders):
        there, there_folders = _scan(copy_root)

    todo = [rel for rel, info in here.items() if rel not in there or not _same(info, there[rel])]
    gone = {rel for rel in there if rel not in here}

    # A renamed or moved file is already on the backup under its old name. Find it and
    # move it there too, instead of copying gigabytes again.
    by_size: dict[int, list[str]] = {}
    for rel in gone:
        by_size.setdefault(there[rel].st_size, []).append(rel)
    copies = []
    for rel in todo:
        match = None
        if rel not in there:
            for old in by_size.get(here[rel].st_size, []):
                if (
                    old in gone
                    and _same(here[rel], there[old])
                    and filecmp.cmp(config.FILES / rel, copy_root / old, shallow=False)
                ):
                    match = old
                    break
        if match is None:
            copies.append(rel)
            continue
        gone.discard(match)
        target = copy_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(target) and not target.samefile(copy_root / match):
            copies.append(rel)
        else:
            os.rename(copy_root / match, target)

    skipped = 0
    for rel in copies:
        source = config.FILES / rel
        try:
            if rel in there and (copy_root / rel).exists():
                _set_aside(home, rel)
            _copy(source, copy_root / rel)
        except FileNotFoundError:
            continue  # deleted or renamed meanwhile; the next run catches up
        except PermissionError:
            skipped += 1  # open in another program

    held = 0
    if gone and not allow_big_removal and len(gone) > 20 and len(gone) > len(there) / 2:
        held = len(gone)
    else:
        for rel in gone:
            _set_aside(home, rel)
        for rel in sorted(there_folders - here_folders, key=len, reverse=True):
            try:
                (copy_root / rel).rmdir()
            except OSError:
                pass
        for rel in here_folders:
            (copy_root / rel).mkdir(parents=True, exist_ok=True)

    _copy_app(home / "app")
    _clear_removed(home / "removed")

    now = time.time()
    if held:
        status.update(
            state="held",
            last=now,
            message=f"{held} files disappeared at once, so their backup copies were kept. "
            "If you deleted them on purpose, let the backup catch up.",
        )
    elif skipped:
        status.update(
            state="ok", last=now, message=f"{skipped} files were in use and will be copied later."
        )
    else:
        status.update(state="ok", last=now, message="")


def _copy_app(target: Path) -> None:
    target.mkdir(exist_ok=True)
    temp = target / "drive.db.copying"
    temp.unlink(missing_ok=True)
    source, copy = sqlite3.connect(config.DB), sqlite3.connect(temp)
    try:
        source.backup(copy)
        copy.execute("DELETE FROM sessions")
        copy.commit()
    finally:
        source.close()
        copy.close()
    os.replace(temp, target / "drive.db")
    shutil.copytree(config.BRAND, target / "brand", dirs_exist_ok=True)


def _clear_removed(folder: Path) -> None:
    if not folder.is_dir():
        return
    oldest = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_REMOVED_DAYS * 86400))
    for day in folder.iterdir():
        if day.is_dir() and len(day.name) == 10 and day.name < oldest:
            shutil.rmtree(day, ignore_errors=True)


def loop(stop: threading.Event) -> None:
    while not stop.is_set():
        run()
        if _wake.wait(EVERY):
            # Let a burst of uploads finish before copying.
            if stop.wait(SETTLE):
                return
            _wake.clear()
