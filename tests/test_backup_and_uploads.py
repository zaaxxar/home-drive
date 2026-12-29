import shutil
import sqlite3
import time

import pytest

from drive.core import config, db, files, mirror, uploads
from drive.core.errors import DriveError, NotFound


def send(user, folder, name, data, piece=4):
    job = uploads.begin(user, folder, name, len(data), 1_700_000_000)
    at = job["received"]
    while at < len(data):
        writer = uploads.Writer(user, job["id"], at)
        writer.write(data[at : at + piece])
        writer.close()
        at = writer.received
    return uploads.finish(user, job["id"])


def test_upload_picks_up_where_it_stopped(mom):
    data = bytes(range(256)) * 40
    job = uploads.begin(mom, "Mom", "Trip/day 1/clip.mov", len(data), 5)
    writer = uploads.Writer(mom, job["id"], 0)
    writer.write(data[:1000])
    writer.close()
    assert not (config.FILES / "Mom/Trip").exists()
    with pytest.raises(DriveError):
        uploads.finish(mom, job["id"])
    with pytest.raises(uploads.OffsetMismatch):
        uploads.Writer(mom, job["id"], 0)

    again = uploads.begin(mom, "Mom", "Trip/day 1/clip.mov", len(data), 5)
    assert again == {"id": job["id"], "received": 1000}
    writer = uploads.Writer(mom, job["id"], 1000)
    writer.write(data[1000:])
    writer.close()
    uploads.finish(mom, job["id"])
    assert (config.FILES / "Mom/Trip/day 1/clip.mov").read_bytes() == data
    assert not list(config.PARTIAL.iterdir())


def test_upload_limits(admin, mom):
    for folder in ("Christmas", "Dad"):
        with pytest.raises(DriveError):
            uploads.begin(mom, folder, "x", 1, 0)
    assert send(mom, "Inbox", "gift.txt", b"secret") == "gift.txt"
    job = uploads.begin(mom, "Mom", "../../escape.txt", 3, 0)
    with pytest.raises(NotFound):
        uploads.status(admin, job["id"])
    writer = uploads.Writer(mom, job["id"], 0)
    with pytest.raises(DriveError):
        writer.write(b"more than three")
    writer.write(b"abc")
    writer.close()
    uploads.finish(mom, job["id"])
    assert (config.FILES / "Mom/escape.txt").exists()
    send(mom, "Mom", "empty.txt", b"")
    assert (config.FILES / "Mom/empty.txt").read_bytes() == b""


def test_access_taken_away_mid_upload(admin, mom):
    from drive.core import auth

    job = uploads.begin(mom, "Mom", "x", 3, 0)
    auth.set_access(admin, mom.id, "Mom", True, False)
    with pytest.raises(DriveError):
        uploads.Writer(mom, job["id"], 0)


@pytest.fixture
def usb(tmp_path):
    folder = tmp_path / "usb"
    folder.mkdir()
    return folder


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


def test_backup_is_an_exact_copy_and_keeps_old_versions(admin, mom, usb):
    mirror.configure(str(usb))
    mirror.run()
    assert mirror.status["state"] == "ok"
    copy = usb / mirror.FOLDER / "files"
    assert tree(copy) == tree(config.FILES)

    files.rename(admin, "Mom", "Mother")
    files.delete(admin, ["Dad/one.txt"])
    time.sleep(0.01)
    (config.FILES / "Christmas/one.txt").write_text("a longer second version")
    mirror.run()
    assert tree(copy) == tree(config.FILES)
    kept = tree(usb / mirror.FOLDER / "removed")
    assert sorted(kept.values()) == [b"Christmas", b"Dad"]

    accounts = sqlite3.connect(usb / mirror.FOLDER / "app" / "drive.db")
    assert accounts.execute("SELECT count(*) FROM users").fetchone()[0] == 2
    assert accounts.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0


def test_same_size_and_time_is_not_enough_to_count_as_a_rename(admin, mom, usb):
    import os

    mirror.configure(str(usb))
    mirror.run()
    old = config.FILES / "Mom/one.txt"
    stamp = old.stat().st_mtime
    old.unlink()
    new = config.FILES / "Mom/other.txt"
    new.write_text("Pop")
    os.utime(new, (stamp, stamp))
    mirror.run()
    assert (usb / mirror.FOLDER / "files/Mom/other.txt").read_text() == "Pop"


def test_backup_holds_when_most_files_vanish(admin, usb):
    files.make_folder(admin, "", "Pictures")
    for n in range(40):
        (config.FILES / "Pictures" / f"{n}.jpg").write_text(str(n))
    mirror.configure(str(usb))
    mirror.run()
    shutil.rmtree(config.FILES / "Pictures")
    mirror.run()
    copy = usb / mirror.FOLDER / "files" / "Pictures"
    assert mirror.status["state"] == "held" and len(list(copy.iterdir())) == 40
    mirror.run(allow_big_removal=True)
    assert mirror.status["state"] == "ok" and not copy.exists()


def test_backup_never_writes_to_an_unknown_drive(admin, usb, tmp_path):
    mirror.configure(str(usb))
    mirror.run()
    shutil.rmtree(usb / mirror.FOLDER)
    mirror.run()
    assert mirror.status["state"] == "missing" and not list(usb.iterdir())

    (usb / mirror.FOLDER).mkdir()
    (usb / mirror.FOLDER / mirror.MARKER).write_text("someone else")
    with pytest.raises(DriveError, match="different setup"):
        mirror.configure(str(usb))
    for bad in ("relative/path", str(tmp_path / "nope"), str(config.FILES)):
        with pytest.raises(DriveError):
            mirror.configure(bad)


def test_old_things_are_cleaned_up(admin, mom):
    files.delete(admin, ["Dad/one.txt"])
    uploads.begin(mom, "Mom", "x", 3, 0)
    with db.connect() as con:
        con.execute("UPDATE trash SET deleted = 0")
        con.execute("UPDATE uploads SET touched = 0")
    files.erase_old_trash()
    uploads.drop_old()
    assert not list(config.TRASH.iterdir()) and not list(config.PARTIAL.iterdir())
