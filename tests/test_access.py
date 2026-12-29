import os

import pytest

from drive.core import auth, config, db, files, paths, uploads
from drive.core.errors import DriveError, NotAllowed, NotFound


def names(entries):
    return sorted(e.name for e in entries)


def test_each_level_of_access(mom):
    assert [p.name for p in files.places(mom)] == ["Christmas", "Inbox", "Mom"]
    assert names(files.list_folder(mom, "Mom")) == ["one.txt", "sub"]
    assert names(files.list_folder(mom, "Christmas/sub")) == ["two.txt"]
    with pytest.raises(NotAllowed):
        files.list_folder(mom, "Inbox")
    with pytest.raises(NotFound):
        files.list_folder(mom, "Dad")


def test_private_folder_looks_the_same_as_a_missing_one(mom):
    with pytest.raises(NotFound) as private:
        files.readable_file(mom, "Dad/one.txt")
    with pytest.raises(NotFound) as missing:
        files.readable_file(mom, "Nope/one.txt")
    assert str(private.value) == str(missing.value)


@pytest.mark.parametrize("folder", ["Christmas", "Inbox", "Dad"])
def test_no_changes_without_both_rights(mom, folder):
    for change in (
        lambda: files.rename(mom, f"{folder}/one.txt", "x.txt"),
        lambda: files.delete(mom, [f"{folder}/one.txt"]),
        lambda: files.move(mom, [f"{folder}/one.txt"], "Mom"),
        lambda: files.make_folder(mom, folder, "new"),
    ):
        with pytest.raises((NotAllowed, NotFound)):
            change()
    assert (config.FILES / folder / "one.txt").exists()


def test_search_and_zip_stay_inside_readable_folders(mom):
    found, _ = files.search(mom, "one")
    assert sorted(e.path for e in found) == ["Christmas/one.txt", "Mom/one.txt"]
    with pytest.raises(NotFound):
        files.zip_items(mom, ["Mom/one.txt", "Dad/one.txt"])
    with pytest.raises(NotAllowed):
        files.zip_items(mom, ["Inbox"])


def test_users_cannot_touch_main_folders(mom):
    for change in (
        lambda: files.make_folder(mom, "", "Mine"),
        lambda: files.rename(mom, "Mom", "Mine"),
        lambda: files.delete(mom, ["Mom"]),
        lambda: files.move(mom, ["Mom"], "Mom/sub"),
    ):
        with pytest.raises(DriveError):
            change()
    assert (config.FILES / "Mom").exists()


def test_users_cannot_manage_people(mom):
    for change in (
        lambda: auth.add_person(mom, "X", "password123", "admin"),
        lambda: auth.set_role(mom, mom.id, "admin"),
        lambda: auth.set_access(mom, mom.id, "Dad", True, True),
        lambda: auth.reset_password(mom, 1, "password123"),
        lambda: auth.remove_person(mom, 1),
        lambda: auth.people(mom),
        lambda: files.erase(mom),
    ):
        with pytest.raises(NotAllowed):
            change()


def test_there_is_always_an_admin(admin):
    with pytest.raises(DriveError):
        auth.set_role(admin, admin.id, "user")
    with pytest.raises(DriveError):
        auth.remove_person(admin, admin.id)
    second = auth.add_person(admin, "Dad", "password123", "admin")
    auth.set_role(admin, admin.id, "user")
    assert auth.person(second.id).is_admin
    with pytest.raises(NotAllowed):
        auth.create_first_admin("Sneaky", "password123")


@pytest.mark.parametrize(
    "bad",
    [
        "../drive.db",
        "Mom/../../drive.db",
        "Mom/../Dad/one.txt",
        "/etc/passwd",
        "Mom//one.txt",
        "Mom/./one.txt",
        "Mom\\..\\Dad",
        "Mom/one.txt\x00",
        "./Dad/one.txt",
        "Dad/one.txt",
    ],
)
def test_no_way_out_of_allowed_folders(mom, bad):
    for attempt in (
        lambda: files.readable_file(mom, bad),
        lambda: files.list_folder(mom, bad),
        lambda: files.delete(mom, [bad]),
        lambda: files.zip_items(mom, [bad]),
        lambda: files.move(mom, ["Mom/one.txt"], bad),
        lambda: uploads.begin(mom, bad, "x.txt", 1, 0),
    ):
        with pytest.raises(DriveError):
            attempt()


@pytest.mark.skipif(os.name == "nt", reason="needs admin rights on Windows")
def test_links_are_not_followed(mom):
    (config.FILES / "Mom" / "door").symlink_to(config.FILES / "Dad")
    (config.FILES / "Mom" / "key").symlink_to(config.DB)
    assert "door" not in names(files.list_folder(mom, "Mom"))
    for rel in ("Mom/door/one.txt", "Mom/key"):
        with pytest.raises(NotFound):
            files.readable_file(mom, rel)


@pytest.mark.parametrize("name", ["", " ", "a/b", "a\\b", "..", "a:b", "CON", "nul.txt", "x."])
def test_bad_names_are_refused(name):
    with pytest.raises(DriveError):
        paths.check_name(name)


@pytest.mark.parametrize("name", ["..", "a:b.jpg", "con.txt", "x" * 400 + ".jpg", ".DS_Store", "  "])
def test_names_from_devices_are_tidied(name):
    paths.check_name(paths.tidy_name(name))


def test_access_follows_a_renamed_folder_but_not_a_new_one(admin, mom):
    files.rename(admin, "Mom", "Mother")
    assert mom.access("Mother") == (True, True)
    assert mom.access("Mom") == (False, False)
    files.delete(admin, ["Mother"])
    files.make_folder(admin, "", "Mother")
    assert mom.access("Mother") == (False, False)


def test_restoring_a_main_folder_brings_access_back(admin, mom):
    files.delete(admin, ["Mom"])
    assert files.list_trash(mom) == []
    files.restore(admin, files.list_trash(admin)[0].id)
    assert mom.access("Mom") == (True, True)
    assert (config.FILES / "Mom" / "sub" / "two.txt").exists()


def test_trash_only_shows_what_you_could_have_deleted(admin, mom):
    files.delete(admin, ["Dad/one.txt", "Mom/sub", "Mom/sub/two.txt"])
    seen = files.list_trash(mom)
    assert [t.origin for t in seen] == ["Mom/sub"]
    files.restore(mom, seen[0].id)
    assert (config.FILES / "Mom/sub/two.txt").exists()
    with pytest.raises(NotFound):
        files.restore(mom, files.list_trash(admin)[0].id)


def test_nothing_is_overwritten(admin, mom):
    files.move(admin, ["Dad/one.txt"], "Mom")
    assert names(files.list_folder(mom, "Mom")) == ["one (1).txt", "one.txt", "sub"]
    files.delete(mom, ["Mom/one.txt"])
    (config.FILES / "Mom" / "one.txt").write_text("newer")
    files.restore(mom, files.list_trash(mom)[0].id)
    assert (config.FILES / "Mom" / "one.txt").read_text() == "newer"
    with pytest.raises(DriveError):
        files.move(mom, ["Mom/sub"], "Mom/sub")


def test_guessing_gets_slowed_down(admin):
    for _ in range(auth.MAX_FAILS):
        with pytest.raises(DriveError, match="don't match"):
            auth.sign_in("Sam", "wrong", "192.168.1.9")
    with pytest.raises(DriveError, match="Too many"):
        auth.sign_in("Sam", "correct horse", "192.168.1.9")
    assert auth.sign_in("sam", "correct horse", "192.168.1.10")


def test_new_password_signs_everyone_else_out(admin, mom):
    token = auth.sign_in("Mom", "mompassword", "192.168.1.5")
    assert auth.user_for(token) == mom
    auth.reset_password(admin, mom.id, "another one")
    assert auth.user_for(token) is None
    stored = db.one("SELECT password FROM users WHERE id = ?", mom.id)["password"]
    assert "another one" not in stored


def test_zip_keeps_files_with_the_same_name(mom):
    import io
    import zipfile

    data = b"".join(files.zip_items(mom, ["Mom/one.txt", "Christmas/one.txt"]))
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert archive.namelist() == ["one.txt", "one (1).txt"]
    assert archive.read("one (1).txt") == b"Christmas"
