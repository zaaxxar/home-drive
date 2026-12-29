"""Settings come from drive.env (or real environment variables, which win)."""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_env_file() -> None:
    env_file = Path(os.environ.get("DRIVE_SETTINGS", ROOT / "drive.env"))
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if value:
            os.environ.setdefault(key.strip(), value.strip("\"'"))


_load_env_file()

PORT = int(os.environ.get("DRIVE_PORT", "8080"))
HOST = os.environ.get("DRIVE_HOST", "0.0.0.0")
DATA = (ROOT / Path(os.environ.get("DRIVE_DATA", "data")).expanduser()).resolve()

FILES = DATA / "files"  # the real folders, readable without this app
TRASH = DATA / "trash"
PARTIAL = DATA / "partial"  # uploads that have not finished yet
CACHE = DATA / "cache"
BRAND = DATA / "brand"
DB = DATA / "drive.db"

TRASH_DAYS = 30
SESSION_DAYS = 30
UPLOAD_KEEP_DAYS = 7
MIN_PASSWORD = 8

# Leave this much room on the disk so an upload can never fill it completely.
RESERVE_BYTES = 500 * 1024 * 1024

# Who may connect. Home networks only, until remote access is added on purpose.
HOME_NETWORKS = [
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
] + [
    ipaddress.ip_network(n.strip())
    for n in os.environ.get("DRIVE_EXTRA_NETWORKS", "").split(",")
    if n.strip()
]

EXTRA_HOSTNAMES = {
    h.strip().lower()
    for h in os.environ.get("DRIVE_EXTRA_HOSTNAMES", "").split(",")
    if h.strip()
}


def make_folders() -> None:
    for folder in (FILES, TRASH, PARTIAL, CACHE, BRAND):
        folder.mkdir(parents=True, exist_ok=True)
