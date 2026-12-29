"""Puts the pages, web addresses and background jobs together."""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager

import reflex as rx
from starlette.applications import Starlette

from . import api
from .core import db, files, media, mirror, uploads
from .guard import HomeOnly
from .state import App, on_problem
from .ui import admin, browse, entry, parts

log = logging.getLogger("drive")


@asynccontextmanager
async def housekeeping():
    """Runs while the server is up: the backup, and a daily tidy."""
    db.setup()
    stop = threading.Event()
    worker = threading.Thread(target=mirror.loop, args=(stop,), name="backup", daemon=True)
    worker.start()

    async def tidy() -> None:
        while True:
            for job in (files.erase_old_trash, uploads.drop_old, media.trim_cache, _forget_old):
                try:
                    await asyncio.to_thread(job)
                except Exception:
                    log.exception("Tidying up failed")
            await asyncio.sleep(86400)

    tidying = asyncio.create_task(tidy())
    try:
        yield
    finally:
        stop.set()
        mirror.nudge()
        tidying.cancel()


def _forget_old() -> None:
    with db.connect() as con:
        con.execute("DELETE FROM sessions WHERE expires < unixepoch()")
        con.execute("DELETE FROM activity WHERE at < unixepoch() - 400 * 86400")


app = rx.App(
    stylesheets=["/app.css"],
    head_components=[
        rx.el.link(rel="icon", href="/icon.svg"),
        rx.el.meta(name="theme-color", content="#e4eaeb"),
        rx.el.meta(name="robots", content="noindex"),
        rx.el.script(src="/app.js", defer=True),
    ],
    api_transformer=[Starlette(routes=api.routes), HomeOnly],
    backend_exception_handler=on_problem,
    toaster=rx.toast.provider(position="top-center", rich_colors=True),
)
app.app_wraps[(5, "Overlay")] = lambda stateful: parts.offline_message() if stateful else None
app.register_lifespan_task(housekeeping)

for route, page, load, title in (
    ("/", browse.files_page, App.open_files, "Files"),
    ("/trash", admin.trash_page, App.open_trash, "Trash"),
    ("/people", admin.people_page, App.open_people, "People"),
    ("/activity", admin.activity_page, App.open_activity, "Activity"),
    ("/settings", admin.settings_page, App.open_settings, "Settings"),
    ("/account", admin.account_page, App.open_account, "Your account"),
    ("/login", entry.login_page, App.open_login, "Sign in"),
    ("/setup", entry.setup_page, App.open_setup, "Set up"),
):
    app.add_page(page, route=route, on_load=load, title=title, description="")
