"""Accounts, passwords, sign-in sessions and folder access."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass

from . import config, db
from .errors import DriveError, NotAllowed


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def access(self, folder: str) -> tuple[bool, bool]:
        """(can read, can write) for one top-level folder."""
        if self.is_admin:
            return True, True
        row = db.one(
            "SELECT can_read, can_write FROM access WHERE user_id = ? AND folder = ?",
            self.id,
            folder,
        )
        return (bool(row["can_read"]), bool(row["can_write"])) if row else (False, False)

    def access_map(self) -> dict[str, tuple[bool, bool]]:
        rows = db.query("SELECT * FROM access WHERE user_id = ?", self.id)
        return {r["folder"]: (bool(r["can_read"]), bool(r["can_write"])) for r in rows}


def require_admin(user: User) -> None:
    if not user.is_admin:
        raise NotAllowed("Only an admin can do that.")


# Passwords ----------------------------------------------------------------

_N, _R, _P = 2**15, 8, 1


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32
    )


def hash_password(password: str) -> str:
    if len(password) < config.MIN_PASSWORD:
        raise DriveError(f"Use at least {config.MIN_PASSWORD} characters for the password.")
    if len(password) > 500:
        raise DriveError("That password is too long.")
    salt = secrets.token_bytes(16)
    key = _scrypt(password, salt, _N, _R, _P)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"{_N}${_R}${_P}${b64(salt)}${b64(key)}"


def check_password(password: str, stored: str) -> bool:
    n, r, p, salt, key = stored.split("$")
    found = _scrypt(password[:500], base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(found, base64.b64decode(key))


_DUMMY = hash_password(secrets.token_hex(8))


# Slowing down guessing ----------------------------------------------------

_fails: dict[tuple[str, str], list[float]] = {}
_fails_lock = threading.Lock()
MAX_FAILS, WINDOW = 8, 300


def _too_many(key: tuple[str, str], limit: int) -> bool:
    now = time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(key, []) if now - t < WINDOW]
        if recent:
            _fails[key] = recent
        else:
            _fails.pop(key, None)
        return len(recent) >= limit


def _note_fail(*keys: tuple[str, str]) -> None:
    with _fails_lock:
        for key in keys:
            _fails.setdefault(key, []).append(time.time())


# Sign in and out ----------------------------------------------------------


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def has_users() -> bool:
    return db.one("SELECT 1 FROM users LIMIT 1") is not None


def _row_user(row) -> User:
    return User(row["id"], row["name"], row["role"])


def start_session(user: User) -> str:
    token = secrets.token_urlsafe(32)
    with db.connect() as con:
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            (_digest(token), user.id, time.time() + config.SESSION_DAYS * 86400),
        )
    return token


def sign_in(name: str, password: str, ip: str) -> str:
    name = name.strip()
    by_name, by_ip = (ip, name.lower()), (ip, "")
    if _too_many(by_name, MAX_FAILS) or _too_many(by_ip, MAX_FAILS * 4):
        raise DriveError("Too many tries. Wait five minutes, then try again.")
    row = db.one("SELECT * FROM users WHERE name = ?", name)
    good = check_password(password, row["password"] if row else _DUMMY)
    if not row or not good:
        _note_fail(by_name, by_ip)
        # Never record what was typed: people put passwords in the name box.
        db.log(row["name"] if row else "Unknown", "sign_in_failed", "", ip, group=True)
        raise DriveError("That name and password don't match.")
    with _fails_lock:
        _fails.pop(by_name, None)
    user = _row_user(row)
    db.log(user.name, "sign_in", "", ip, group=True)
    return start_session(user)


def sign_out(token: str) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def user_for(token: str | None) -> User | None:
    if not token:
        return None
    row = db.one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires > ?",
        _digest(token),
        time.time(),
    )
    return _row_user(row) if row else None


# Managing people ----------------------------------------------------------


def _check_person_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or len(name) > 40:
        raise DriveError("Type a name up to 40 characters long.")
    if name.lower() == "unknown":
        raise DriveError("Pick a different name.")
    return name


def create_first_admin(name: str, password: str) -> User:
    name, hashed = _check_person_name(name), hash_password(password)
    with db.connect() as con:
        # Same transaction as the insert, so two people can't both be first.
        if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise NotAllowed("This is already set up. Sign in instead.")
        cur = con.execute(
            "INSERT INTO users (name, password, role, created) VALUES (?, ?, 'admin', ?)",
            (name, hashed, time.time()),
        )
        user = User(cur.lastrowid, name, "admin")
    db.log(name, "setup", "")
    return user


def add_person(by: User, name: str, password: str, role: str) -> User:
    require_admin(by)
    name, hashed = _check_person_name(name), hash_password(password)
    if role not in ("admin", "user"):
        raise DriveError("Pick a role.")
    with db.connect() as con:
        if con.execute("SELECT 1 FROM users WHERE name = ?", (name,)).fetchone():
            raise DriveError(f"There's already someone called {name}.")
        cur = con.execute(
            "INSERT INTO users (name, password, role, created) VALUES (?, ?, ?, ?)",
            (name, hashed, role, time.time()),
        )
    db.log(by.name, "person_added", name, role)
    return User(cur.lastrowid, name, role)


def people(by: User) -> list[User]:
    require_admin(by)
    return [_row_user(r) for r in db.query("SELECT * FROM users ORDER BY name")]


def person(user_id: int) -> User:
    row = db.one("SELECT * FROM users WHERE id = ?", user_id)
    if not row:
        raise DriveError("That person was already removed.")
    return _row_user(row)


def _keep_one_admin(con, user_id: int) -> None:
    others = con.execute(
        "SELECT 1 FROM users WHERE role = 'admin' AND id != ? LIMIT 1", (user_id,)
    ).fetchone()
    if not others:
        raise DriveError("There has to be at least one admin. Make someone else an admin first.")


def set_role(by: User, user_id: int, role: str) -> None:
    require_admin(by)
    if role not in ("admin", "user"):
        raise DriveError("Pick a role.")
    target = person(user_id)
    with db.connect() as con:
        if role != "admin":
            _keep_one_admin(con, user_id)
        con.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    db.log(by.name, "role_changed", target.name, role)


def remove_person(by: User, user_id: int) -> None:
    require_admin(by)
    target = person(user_id)
    with db.connect() as con:
        if target.is_admin:
            _keep_one_admin(con, user_id)
        con.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.log(by.name, "person_removed", target.name)


def reset_password(by: User, user_id: int, password: str) -> None:
    """An admin sets a new password. That person is signed out everywhere."""
    require_admin(by)
    target, hashed = person(user_id), hash_password(password)
    with db.connect() as con:
        con.execute("UPDATE users SET password = ? WHERE id = ?", (hashed, user_id))
        con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    db.log(by.name, "password_reset", target.name)


def change_own_password(user: User, current: str, new: str, token: str) -> None:
    key = ("own-password", str(user.id))
    if _too_many(key, MAX_FAILS):
        raise DriveError("Too many tries. Wait five minutes, then try again.")
    row = db.one("SELECT password FROM users WHERE id = ?", user.id)
    if not row or not check_password(current, row["password"]):
        _note_fail(key)
        raise DriveError("Your current password isn't right.")
    hashed = hash_password(new)
    with db.connect() as con:
        con.execute("UPDATE users SET password = ? WHERE id = ?", (hashed, user.id))
        con.execute(
            "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
            (user.id, _digest(token)),
        )
    db.log(user.name, "password_changed", "")


def set_access(by: User, user_id: int, folder: str, read: bool, write: bool) -> None:
    require_admin(by)
    target = person(user_id)
    if target.is_admin:
        raise DriveError("Admins can always open everything.")
    with db.connect() as con:
        if read or write:
            con.execute(
                "INSERT INTO access VALUES (?, ?, ?, ?) ON CONFLICT (user_id, folder) "
                "DO UPDATE SET can_read = excluded.can_read, can_write = excluded.can_write",
                (user_id, folder, int(read), int(write)),
            )
        else:
            con.execute(
                "DELETE FROM access WHERE user_id = ? AND folder = ?", (user_id, folder)
            )
    level = {
        (True, True): "view and add",
        (True, False): "view only",
        (False, True): "add only",
        (False, False): "no access",
    }[(read, write)]
    db.log(by.name, "access_changed", folder, f"{target.name}: {level}")
