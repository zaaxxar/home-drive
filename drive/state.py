"""What each open page knows, and what its buttons do.

Every action looks up who is signed in and asks the core modules to do the work. The core
modules check access themselves, so a tampered page can't do more than its owner may.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from dataclasses import dataclass, field, replace
from http.cookies import CookieError, SimpleCookie
from urllib.parse import quote, unquote

import reflex as rx

from .api import COOKIE, NOTE, SHOWN, on_this_machine, setup_code
from .core import auth, brand, config, db, files, media, mirror, paths
from .core.errors import DriveError

PAGE = 200


class SignedOut(Exception):
    pass


@dataclass(frozen=True)
class Row:
    name: str
    path: str
    kind: str
    href: str = ""
    thumb: str = ""
    size: str = ""
    when: str = ""
    where: str = ""
    ext: str = ""
    color: int = 0


@dataclass(frozen=True)
class Spot:
    """A top-level folder in the sidebar and on the home page."""

    name: str
    href: str
    color: int
    note: str
    can_write: bool
    peek: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Crumb:
    name: str
    href: str


@dataclass(frozen=True)
class Preview:
    name: str = ""
    path: str = ""
    mode: str = ""  # image, video, audio, frame or none
    src: str = ""
    download: str = ""


@dataclass(frozen=True)
class Person:
    id: int
    name: str
    is_admin: bool
    note: str
    is_me: bool


@dataclass(frozen=True)
class AccessRow:
    key: str
    label: str
    read: bool
    write: bool
    locked: bool


@dataclass(frozen=True)
class TrashRow:
    id: str
    name: str
    is_dir: bool
    where: str
    size: str
    note: str


@dataclass(frozen=True)
class LogRow:
    when: str
    who: str
    text: str


# Wording ------------------------------------------------------------------


def size_text(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000:
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.2f} TB"


def when_text(stamp: float, clock: bool = False) -> str:
    then, now = time.localtime(stamp), time.localtime()
    hour = time.strftime("%I:%M %p", then).lstrip("0")
    if then[:3] == now[:3]:
        return f"Today, {hour}"
    day = f"{time.strftime('%b', then)} {then.tm_mday}"
    if then.tm_year != now.tm_year:
        day += f", {then.tm_year}"
    return f"{day}, {hour}" if clock else day


def folder_href(rel: str) -> str:
    return f"/?path={quote(rel, safe='/')}" if rel else "/"


def file_url(kind: str, rel: str, modified: float = 0) -> str:
    return f"/api/{kind}?path={quote(rel, safe='/')}" + (f"&v={int(modified)}" if modified else "")


def access_note(read: bool, write: bool) -> str:
    if read and write:
        return ""
    return "View only" if read else "Add only"


def log_text(row) -> str:
    target, detail, count = row["target"], row["detail"], row["count"]
    match row["action"]:
        case "uploaded" if count > 1:
            return f"added {count} files to {target}, most recently {detail}"
        case "uploaded":
            return f"added {detail} to {target}"
        case "folder_added":
            return f"made the folder {target}"
        case "renamed":
            return f"renamed {target} to {detail}"
        case "moved":
            return f"moved {target} to {detail}"
        case "deleted":
            return f"put {target} in the trash"
        case "restored":
            return f"restored {target}"
        case "erased":
            return f"erased {target} for good"
        case "sign_in":
            return f"signed in from {detail}"
        case "sign_in_failed":
            tries = f"{count} failed sign-ins" if count > 1 else "a failed sign-in"
            return f"had {tries} from {detail}"
        case "setup":
            return "set everything up"
        case "person_added":
            return f"added {target} as {'an admin' if detail == 'admin' else 'a user'}"
        case "person_removed":
            return f"removed {target}"
        case "role_changed":
            return f"made {target} {'an admin' if detail == 'admin' else 'a user'}"
        case "password_reset":
            return f"set a new password for {target}"
        case "password_changed":
            return "changed their password"
        case "access_changed":
            return f"changed access to {target}. {detail}"
        case "branding_changed":
            return "changed the name, logo or color"
        case "backup_changed":
            return "changed the backup drive"
    return row["action"]


async def run(function, *args):
    """Disk work happens on another thread, so one slow folder doesn't freeze everyone."""
    return await asyncio.to_thread(function, *args)


class App(rx.State):
    ready: bool = False
    my_name: str = ""
    my_initial: str = ""
    is_admin: bool = False
    _my_id: int = 0

    brand_name: str = ""
    brand_logo: str = ""
    accent: str = "pine"
    accent_hex: str = brand.ACCENTS["pine"]

    note: str = ""  # one message carried over from a form
    needs_code: bool = False

    spots: list[Spot] = []
    space_text: str = ""
    space_percent: int = 0

    # The open folder or search
    path: str = ""
    query: str = ""
    heading: str = ""
    crumbs: list[Crumb] = []
    can_read: bool = False
    can_write: bool = False
    folder_color: int = 0
    rows: list[Row] = []
    total: int = 0
    cut_short: bool = False
    _entries: list[files.Entry] = []
    _limit: int = PAGE
    view: str = rx.LocalStorage("grid", name="drive-view")
    sort: str = rx.LocalStorage("name", name="drive-sort")
    selected: list[str] = []

    dialog: str = ""
    dialog_title: str = ""
    draft: str = ""
    _subject: str = ""

    preview: Preview = Preview()

    move_path: str = ""
    move_crumbs: list[str] = []
    move_choices: list[str] = []

    persons: list[Person] = []
    access_rows: list[AccessRow] = []
    _access_mode: str = ""

    trash: list[TrashRow] = []
    log_rows: list[LogRow] = []
    _log_limit: int = 100
    log_more: bool = False

    backup_path: str = ""
    backup_state: str = "off"
    backup_text: str = ""
    backup_same_disk: bool = False
    files_location: str = ""

    # Who is this? ---------------------------------------------------------

    def _cookie(self, name: str) -> str:
        jar = SimpleCookie()
        try:
            jar.load(self.router.headers.cookie or "")
        except CookieError:
            return ""
        return jar[name].value if name in jar else ""

    async def _me(self) -> auth.User:
        user = await run(auth.user_for, self._cookie(COOKIE))
        if user is None:
            raise SignedOut
        if self._my_id and self._my_id != user.id:
            self.reset()
        self._my_id, self.my_name, self.is_admin = user.id, user.name, user.is_admin
        self.my_initial = user.name[0].upper()
        return user

    async def _load_brand(self) -> None:
        look = await run(brand.current)
        self.brand_name, self.brand_logo = look["name"], look["logo"]
        self.accent, self.accent_hex = look["accent"], brand.ACCENTS[look["accent"]]

    def _title(self, text: str):
        whole = f"{text} – {self.brand_name}" if self.brand_name else text
        return rx.call_script(f"document.title = {json.dumps(whole)}")

    async def _open_page(self) -> auth.User:
        """Shared by every signed-in page."""
        user = await self._me()
        await self._load_brand()
        self.dialog, self.selected, self.preview = "", [], Preview()
        self.path = self.query = ""
        self.note = unquote(self._cookie(NOTE))
        await self._load_spots(user)
        return user

    async def _load_spots(self, user: auth.User) -> None:
        def load() -> tuple[list[files.Place], object]:
            return files.places(user), shutil.disk_usage(config.FILES)

        places, disk = await run(load)
        self.spots = [
            Spot(p.name, folder_href(p.name), p.color, access_note(p.can_read, p.can_write), p.can_write)
            for p in places
        ]
        self.space_percent = round(100 * (1 - disk.free / disk.total))
        self.space_text = f"{size_text(disk.free)} free of {size_text(disk.total)}"

    # Signing in -----------------------------------------------------------

    @rx.event
    async def open_login(self):
        if not await run(auth.has_users):
            return rx.redirect("/setup")
        if await run(auth.user_for, self._cookie(COOKIE)):
            return rx.redirect("/")
        self.reset()
        await self._load_brand()
        self.note = unquote(self._cookie(NOTE))
        self.ready = True
        return self._title("Sign in")

    @rx.event
    async def open_setup(self):
        if await run(auth.has_users):
            return rx.redirect("/login")
        self.reset()
        await self._load_brand()
        self.note = unquote(self._cookie(NOTE))
        self.needs_code = not on_this_machine(self.router.session.client_ip)
        await run(setup_code)
        self.ready = True
        return self._title("Set up")

    # Files page -----------------------------------------------------------

    @rx.event
    async def open_files(self):
        if not await run(auth.has_users):
            return rx.redirect("/setup")
        user = await self._open_page()
        params = self.router.url.query_parameters
        self.path, self.query = params.get("path", ""), params.get("q", "").strip()[:200]
        self._limit = PAGE
        try:
            await self._load_files(user)
        except DriveError as err:
            self.path, self.query = "", ""
            await self._load_files(user)
            self.ready = True
            return [rx.redirect("/", replace=True), rx.toast.error(str(err))]
        self.ready = True
        return self._title(self.heading)

    async def _load_files(self, user: auth.User) -> None:
        self._entries, self.cut_short = [], False
        self.can_read = self.can_write = False
        self.crumbs = []
        if self.query:
            self.heading = f"Results for “{self.query}”"
            self._entries, self.cut_short = await run(files.search, user, self.query)
            self.can_read = True
        elif self.path:
            place = paths.top(self.path)
            self.can_read, self.can_write = await run(user.access, place)
            parts = self.path.split("/")
            self.heading = parts[-1]
            self.crumbs = [
                Crumb(part, folder_href("/".join(parts[: i + 1])))
                for i, part in enumerate(parts[:-1])
            ]
            self.folder_color = next((s.color for s in self.spots if s.name == place), 0)
            if self.can_read or not self.can_write:
                self._entries = await run(files.list_folder, user, self.path)
        else:
            self.heading = "Home"
            await self._load_peeks()
        self._show()

    async def _load_peeks(self) -> None:
        def look(name: str) -> list[str]:
            return [
                file_url("thumb", e.path, e.modified) for e in files.newest_pictures(name)
            ]

        spots = []
        for spot in self.spots:
            peek = [] if spot.note == "Add only" else await run(look, spot.name)
            spots.append(replace(spot, peek=peek))
        self.spots = spots

    def _show(self) -> None:
        keys = {
            "name": (lambda e: e.name.lower(), False),
            "newest": (lambda e: e.modified, True),
            "oldest": (lambda e: e.modified, False),
            "largest": (lambda e: e.size, True),
        }
        key, backwards = keys.get(self.sort, keys["name"])
        self._entries = sorted(self._entries, key=key, reverse=backwards)
        self._entries.sort(key=lambda e: e.kind != "folder")
        colors = {s.name: s.color for s in self.spots}
        self.total = len(self._entries)
        self.rows = [
            Row(
                name=e.name,
                path=e.path,
                kind=e.kind,
                href=folder_href(e.path) if e.kind == "folder" else "",
                thumb=file_url("thumb", e.path, e.modified) if e.kind in ("image", "video") else "",
                size="" if e.kind == "folder" else size_text(e.size),
                when=when_text(e.modified),
                where=e.path.rpartition("/")[0].replace("/", " / ") if self.query else "",
                ext=e.name.rpartition(".")[2].upper()[:5] if "." in e.name[1:] else "",
                color=colors.get(e.path.partition("/")[0], 0),
            )
            for e in self._entries[: self._limit]
        ]
        shown = {r.path for r in self.rows}
        self.selected = [p for p in self.selected if p in shown]

    @rx.var
    def has_more(self) -> bool:
        return self.total > len(self.rows)

    @rx.var
    def count_text(self) -> str:
        if self.cut_short:
            return f"First {self.total} matches"
        return "1 item" if self.total == 1 else f"{self.total} items"

    @rx.var
    def picked(self) -> int:
        return len(self.selected)

    @rx.var
    def all_picked(self) -> bool:
        return bool(self.rows) and len(self.selected) == len(self.rows)

    @rx.var
    def can_change_picked(self) -> bool:
        writable = {s.name for s in self.spots if s.can_write and not s.note}
        return all("/" in p and p.partition("/")[0] in writable for p in self.selected)

    @rx.var
    def picked_download(self) -> str:
        """A single file downloads as itself; anything else as a zip. Empty when too many
        are chosen to fit in one web address."""
        if self.all_picked and self.path and not self.has_more:
            return f"/api/zip?path={quote(self.path, safe='/')}"
        chosen = [r for r in self.rows if r.path in set(self.selected)]
        if len(chosen) == 1 and chosen[0].kind != "folder":
            return file_url("file", chosen[0].path) + "&download=1"
        address = "/api/zip?" + "&".join(f"path={quote(r.path, safe='/')}" for r in chosen)
        return address if len(address) < 30000 else ""

    @rx.event
    def too_many(self):
        return rx.toast.error("That's too many for one download. Pick fewer, or the whole folder.")

    @rx.event
    async def refresh(self):
        user = await self._me()
        await self._load_spots(user)
        await self._load_files(user)

    @rx.event
    async def show_more(self):
        self._limit += PAGE
        self._show()

    @rx.event
    def set_view(self, view: str):
        self.view = "list" if view == "list" else "grid"

    @rx.event
    def set_sort(self, sort: str):
        self.sort = sort
        self._show()

    @rx.event
    def search(self, form: dict):
        text = str(form.get("q", "")).strip()
        return rx.redirect(f"/?q={quote(text)}" if text else "/")

    @rx.event
    def toggle(self, path: str):
        if path in self.selected:
            self.selected = [p for p in self.selected if p != path]
        else:
            self.selected = [*self.selected, path]

    @rx.event
    def toggle_all(self):
        self.selected = [] if self.all_picked else [r.path for r in self.rows]

    @rx.event
    def clear_selection(self):
        self.selected = []

    # Looking at one file --------------------------------------------------

    def _viewable(self) -> list[files.Entry]:
        return [e for e in self._entries if e.kind != "folder"]

    def _set_preview(self, entry: files.Entry) -> None:
        ext = "." + entry.name.rpartition(".")[2].lower()
        plain = file_url("file", entry.path, entry.modified)
        mode, src = "none", plain
        if entry.kind == "image":
            mode = "image"
            if ext in media.NEEDS_CONVERTING:
                src = file_url("large", entry.path, entry.modified)
        elif ext in SHOWN:
            mode = {"pdf": "frame", "text": "frame"}.get(entry.kind, entry.kind)
        self.preview = Preview(
            entry.name, entry.path, mode, src, file_url("file", entry.path) + "&download=1"
        )

    @rx.event
    def open_file(self, path: str):
        for entry in self._viewable():
            if entry.path == path:
                self._set_preview(entry)

    @rx.event
    def step_preview(self, by: int):
        items = self._viewable()
        for n, entry in enumerate(items):
            if entry.path == self.preview.path:
                self._set_preview(items[(n + by) % len(items)])
                return

    @rx.event
    def close_preview(self, _open: bool = False):
        self.preview = Preview()

    # Dialogs --------------------------------------------------------------

    @rx.event
    def dialog_changed(self, is_open: bool):
        if not is_open:
            self.dialog = ""

    @rx.event
    def close_dialog(self):
        self.dialog = ""

    @rx.event
    def ask_new_folder(self):
        self.dialog = "new_folder"
        self.dialog_title = f"New folder in {self.heading}" if self.path else "New main folder"

    @rx.event
    async def make_folder(self, form: dict):
        user = await self._me()
        made = await run(files.make_folder, user, self.path, str(form.get("name", "")))
        self.dialog = ""
        await self._load_spots(user)
        await self._load_files(user)
        if not self.path:
            await self._open_folder_access(user, made)

    @rx.event
    def ask_rename(self):
        if len(self.selected) == 1:
            self._subject = self.selected[0]
            self.draft = self._subject.rpartition("/")[2]
            self.dialog = "rename"

    @rx.event
    def ask_rename_place(self):
        self._subject, self.draft, self.dialog = self.path, self.path, "rename"

    @rx.event
    async def rename(self, form: dict):
        user = await self._me()
        new = await run(files.rename, user, self._subject, str(form.get("name", "")))
        self.dialog, self.selected = "", []
        if self._subject == self.path:
            return rx.redirect(folder_href(new))
        await self._load_files(user)

    @rx.event
    def ask_delete(self):
        names = [p.rpartition("/")[2] for p in self.selected]
        self._subject = ""
        self.dialog_title = f"“{names[0]}”" if len(names) == 1 else f"{len(names)} items"
        self.dialog = "delete"

    @rx.event
    def ask_delete_place(self):
        self._subject, self.dialog_title, self.dialog = self.path, f"“{self.path}”", "delete"

    @rx.event
    async def delete(self):
        user = await self._me()
        items = [self._subject] if self._subject else self.selected
        await run(files.delete, user, items)
        gone_place = bool(self._subject)
        self.dialog, self.selected, self._subject = "", [], ""
        done = rx.toast.success("Moved to the trash.")
        if gone_place:
            return [rx.redirect("/"), done]
        await self._load_files(user)
        return done

    # Moving ---------------------------------------------------------------

    @rx.event
    async def ask_move(self):
        self.dialog = "move"
        await self._load_move("")

    async def _load_move(self, path: str) -> None:
        user = await self._me()
        self.move_path = path
        self.move_crumbs = path.split("/") if path else []
        if not path:
            self.move_choices = [s.name for s in self.spots if s.can_write]
            return
        read, write = await run(user.access, paths.top(path))
        inside = await run(files.list_folder, user, path) if read and write else []
        self.move_choices = sorted(
            (e.name for e in inside if e.kind == "folder" and e.path not in self.selected),
            key=str.lower,
        )

    @rx.event
    async def move_into(self, name: str):
        await self._load_move(f"{self.move_path}/{name}" if self.move_path else name)

    @rx.event
    async def move_up(self):
        await self._load_move(self.move_path.rpartition("/")[0])

    @rx.event
    async def move_here(self):
        user = await self._me()
        moved = await run(files.move, user, self.selected, self.move_path)
        self.dialog, self.selected = "", []
        await self._load_files(user)
        if moved:
            return rx.toast.success(f"Moved to {self.move_path.rpartition('/')[2]}.")
        return rx.toast.info("Already in that folder.")

    # People and access ----------------------------------------------------

    @rx.event
    async def open_people(self):
        user = await self._open_page()
        if not user.is_admin:
            return rx.redirect("/")
        await self._load_people(user)
        self.ready = True
        return self._title("People")

    async def _load_people(self, user: auth.User) -> None:
        def load() -> list[Person]:
            real = {s.name for s in self.spots}
            result = []
            for p in auth.people(user):
                names = [
                    name + (f" ({access_note(*given).lower()})" if access_note(*given) else "")
                    for name, given in sorted(p.access_map().items(), key=lambda i: i[0].lower())
                    if name in real
                ]
                if p.is_admin:
                    text = "Admin. Opens everything and manages people."
                elif not names:
                    text = "Can't open any folders yet."
                else:
                    text = "Can use " + ", ".join(names)
                result.append(Person(p.id, p.name, p.is_admin, text, p.id == user.id))
            return result

        self.persons = await run(load)

    @rx.event
    def ask_add_person(self):
        self.dialog = "add_person"

    @rx.event
    async def add_person(self, form: dict):
        user = await self._me()
        role = "admin" if form.get("role") == "admin" else "user"
        added = await run(
            auth.add_person, user, str(form.get("name", "")), str(form.get("password", "")), role
        )
        self.dialog = ""
        await self._load_people(user)
        if not added.is_admin:
            await self._open_person_access(user, added.id)

    @rx.event
    async def set_role(self, person_id: int, role: str):
        user = await self._me()
        await run(auth.set_role, user, person_id, role)
        if person_id == user.id:
            return rx.redirect("/")
        await self._load_people(user)

    @rx.event
    def ask_reset(self, person_id: int, name: str):
        self._subject, self.dialog_title, self.dialog = str(person_id), name, "reset"

    @rx.event
    async def reset_password(self, form: dict):
        user = await self._me()
        await run(auth.reset_password, user, int(self._subject), str(form.get("password", "")))
        self.dialog = ""
        if int(self._subject) == user.id:
            return rx.redirect("/login")
        return rx.toast.success(f"New password set for {self.dialog_title}.")

    @rx.event
    def ask_remove(self, person_id: int, name: str):
        self._subject, self.dialog_title, self.dialog = str(person_id), name, "remove"

    @rx.event
    async def remove_person(self):
        user = await self._me()
        await run(auth.remove_person, user, int(self._subject))
        self.dialog = ""
        if int(self._subject) == user.id:
            return rx.redirect("/login")
        await self._load_people(user)
        return rx.toast.success(f"{self.dialog_title} was removed.")

    async def _open_person_access(self, user: auth.User, person_id: int) -> None:
        auth.require_admin(user)
        target = await run(auth.person, person_id)
        given = await run(target.access_map)
        self._access_mode, self._subject = "person", str(person_id)
        self.dialog_title = f"What {target.name} can use"
        self.access_rows = [
            AccessRow(s.name, s.name, *given.get(s.name, (False, False)), False) for s in self.spots
        ]
        self.dialog = "access"

    async def _open_folder_access(self, user: auth.User, folder: str) -> None:
        auth.require_admin(user)

        def load() -> list[AccessRow]:
            return [
                AccessRow(str(p.id), p.name, *p.access(folder), p.is_admin)
                for p in auth.people(user)
            ]

        self._access_mode, self._subject = "folder", folder
        self.dialog_title = f"Who can use {folder}"
        self.access_rows = await run(load)
        self.dialog = "access"

    @rx.event
    async def ask_person_access(self, person_id: int):
        await self._open_person_access(await self._me(), person_id)

    @rx.event
    async def ask_folder_access(self):
        await self._open_folder_access(await self._me(), self.path)

    @rx.event
    async def flip_access(self, key: str, what: str):
        user = await self._me()
        rows = []
        for row in self.access_rows:
            if row.key == key and not row.locked:
                row = replace(row, **{what: not getattr(row, what)})
                if self._access_mode == "person":
                    person_id, folder = int(self._subject), key
                else:
                    person_id, folder = int(key), self._subject
                await run(auth.set_access, user, person_id, folder, row.read, row.write)
            rows.append(row)
        self.access_rows = rows
        if self._access_mode == "person":
            await self._load_people(user)

    # Trash ----------------------------------------------------------------

    @rx.event
    async def open_trash(self):
        await self._load_trash(await self._open_page())
        self.ready = True
        return self._title("Trash")

    async def _load_trash(self, user: auth.User) -> None:
        self.trash = [
            TrashRow(
                t.id,
                t.name,
                t.is_dir,
                t.origin.rpartition("/")[0].replace("/", " / ") or "Home",
                size_text(t.size),
                f"{t.deleted_by}, {when_text(t.deleted)}",
            )
            for t in await run(files.list_trash, user)
        ]

    @rx.event
    async def restore(self, trash_id: str):
        user = await self._me()
        back = await run(files.restore, user, trash_id)
        await self._load_spots(user)
        await self._load_trash(user)
        return rx.toast.success(f"Restored to {back.rpartition('/')[0] or 'Home'}.")

    @rx.event
    def ask_erase(self, trash_id: str, name: str):
        self._subject, self.dialog_title, self.dialog = trash_id, f"“{name}”", "erase"

    @rx.event
    def ask_erase_all(self):
        self._subject, self.dialog_title, self.dialog = "", "everything in the trash", "erase"

    @rx.event
    async def erase(self):
        user = await self._me()
        await run(files.erase, user, [self._subject] if self._subject else None)
        self.dialog = ""
        await self._load_spots(user)
        await self._load_trash(user)

    # Activity -------------------------------------------------------------

    @rx.event
    async def open_activity(self):
        user = await self._open_page()
        if not user.is_admin:
            return rx.redirect("/")
        self._log_limit = 100
        await self._load_log()
        self.ready = True
        return self._title("Activity")

    async def _load_log(self) -> None:
        found = await run(
            db.query, "SELECT * FROM activity ORDER BY at DESC, id DESC LIMIT ?", self._log_limit + 1
        )
        self.log_more = len(found) > self._log_limit
        self.log_rows = [
            LogRow(when_text(r["at"], clock=True), r["who"], log_text(r))
            for r in found[: self._log_limit]
        ]

    @rx.event
    async def more_log(self):
        auth.require_admin(await self._me())
        self._log_limit += 200
        await self._load_log()

    # Settings -------------------------------------------------------------

    @rx.event
    async def open_settings(self):
        user = await self._open_page()
        if not user.is_admin:
            return rx.redirect("/")
        self.files_location = str(config.FILES)
        await self._load_backup()
        self.ready = True
        return self._title("Settings")

    async def _load_backup(self) -> None:
        self.backup_path = await run(mirror.location)
        self.backup_same_disk = await run(mirror.same_disk)
        self.backup_state = mirror.status["state"] if self.backup_path else "off"
        last = mirror.status["last"]
        self.backup_text = {
            "off": "Off. Files exist in one place only.",
            "waiting": "Starting the first copy.",
            "copying": "Copying now.",
            "ok": f"Up to date. Last copied {when_text(last, clock=True)}." if last else "",
            "missing": "The backup drive isn't connected. Copying resumes when it's back.",
            "held": mirror.status["message"],
            "problem": mirror.status["message"],
        }[self.backup_state]
        if self.backup_state == "ok" and mirror.status["message"]:
            self.backup_text += " " + mirror.status["message"]

    @rx.event
    async def save_backup(self, form: dict):
        user = await self._me()
        auth.require_admin(user)
        await run(mirror.configure, str(form.get("path", "")))
        await run(db.log, user.name, "backup_changed", "")
        await self._load_backup()
        if self.backup_path:
            return App.back_up_now(False)

    @rx.event(background=True)
    async def back_up_now(self, allow_removal: bool):
        async with self:
            auth.require_admin(await self._me())
            self.backup_state, self.backup_text = "copying", "Copying now."
        await run(mirror.run, allow_removal)
        async with self:
            await self._load_backup()

    # Account --------------------------------------------------------------

    @rx.event
    async def open_account(self):
        await self._open_page()
        self.ready = True
        return self._title("Your account")

    @rx.event
    async def change_password(self, form: dict):
        user = await self._me()
        new = str(form.get("new", ""))
        if new != str(form.get("again", "")):
            raise DriveError("The two new passwords don't match.")
        await run(
            auth.change_own_password, user, str(form.get("current", "")), new, self._cookie(COOKIE)
        )
        return rx.toast.success("Password changed. Other devices were signed out.")


def on_problem(exception: Exception):
    """Turn a problem in any action into something useful for the person."""
    if isinstance(exception, SignedOut):
        return rx.redirect("/login")
    if isinstance(exception, DriveError):
        return rx.toast.error(str(exception))
    import logging

    logging.getLogger("drive").error("Unexpected problem", exc_info=exception)
    return rx.toast.error("Something went wrong. Details are in the window running the app.")
