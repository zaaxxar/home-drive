import importlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DRIVE_DATA"] = "/nonexistent-set-by-each-test"

from drive.core import auth, config, db, files, mirror


@pytest.fixture(autouse=True)
def drive(tmp_path, monkeypatch):
    """A fresh, empty drive for every test."""
    data = tmp_path / "data"
    monkeypatch.setattr(config, "DATA", data)
    for name, value in {
        "FILES": data / "files",
        "TRASH": data / "trash",
        "PARTIAL": data / "partial",
        "CACHE": data / "cache",
        "BRAND": data / "brand",
        "DB": data / "drive.db",
    }.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(config, "RESERVE_BYTES", 0)
    auth._fails.clear()
    db.setup()
    mirror.status.update(state="off", message="", last=0.0)
    importlib.invalidate_caches()
    return data


@pytest.fixture
def admin():
    return auth.create_first_admin("Sam", "correct horse")


@pytest.fixture
def mom(admin):
    """Can view and change Mom, only view Christmas, only add to Inbox, and not see Dad."""
    for name in ("Mom", "Dad", "Christmas", "Inbox"):
        files.make_folder(admin, "", name)
        (config.FILES / name / "one.txt").write_text(name)
        (config.FILES / name / "sub").mkdir()
        (config.FILES / name / "sub" / "two.txt").write_text(name * 2)
    person = auth.add_person(admin, "Mom", "mompassword", "user")
    auth.set_access(admin, person.id, "Mom", True, True)
    auth.set_access(admin, person.id, "Christmas", True, False)
    auth.set_access(admin, person.id, "Inbox", False, True)
    return person
