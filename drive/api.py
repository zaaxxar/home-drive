"""Plain web addresses for things a page can't do over its live connection:
signing in, sending and receiving files, and showing pictures."""

from __future__ import annotations

import functools
import logging
import mimetypes
import re
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

from .core import auth, brand, config, db, files, media, uploads
from .core.errors import DriveError
from .guard import is_home_address

log = logging.getLogger("drive.api")

COOKIE = "drive_session"
NOTE = "drive_note"

# The only types ever shown inside the browser. Anything else (web pages, SVG, unknown
# files) is always downloaded, so an uploaded file can't run code as this site.
SHOWN = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/webm",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".pdf": "application/pdf",
} | dict.fromkeys(
    [".txt", ".md", ".csv", ".log", ".json", ".xml", ".yaml", ".yml", ".ini", ".srt"],
    "text/plain; charset=utf-8",
)


def signed_in(handler):
    """Pass the signed-in person to a handler and turn known problems into clear replies."""

    @functools.wraps(handler)
    async def wrapped(request: Request) -> Response:
        user = await run_in_threadpool(auth.user_for, request.cookies.get(COOKIE))
        if user is None:
            return JSONResponse({"error": "Sign in again."}, 401)
        try:
            return await handler(request, user)
        except uploads.OffsetMismatch as err:
            return JSONResponse({"error": str(err), "received": err.received}, err.status)
        except DriveError as err:
            return JSONResponse({"error": str(err)}, err.status)

    return wrapped


# Signing in ---------------------------------------------------------------


def _with_cookie(response: Response, token: str) -> Response:
    response.set_cookie(
        COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/"
    )
    return response


def _back(page: str, message: str) -> Response:
    """Return to a page with a message, carried in a cookie that lives a few seconds."""
    response = RedirectResponse(page, 303)
    response.set_cookie(NOTE, quote(message), max_age=8, httponly=True, samesite="lax", path="/")
    return response


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


async def login(request: Request) -> Response:
    form = await request.form()
    try:
        token = await run_in_threadpool(
            auth.sign_in, str(form.get("name", "")), str(form.get("password", "")), _ip(request)
        )
    except DriveError as err:
        return _back("/login", str(err))
    return _with_cookie(RedirectResponse("/", 303), token)


async def logout(request: Request) -> Response:
    if token := request.cookies.get(COOKIE):
        await run_in_threadpool(auth.sign_out, token)
    response = RedirectResponse("/login", 303)
    response.delete_cookie(COOKIE, path="/")
    return response


def on_this_machine(ip: str) -> bool:
    return is_home_address(ip) and (ip.startswith("127.") or ip in ("::1", "::ffff:127.0.0.1"))


def setup_code() -> str:
    """Printed in the window that runs the app, so only its owner can become admin."""
    import secrets

    code = db.get_setting("setup_code")
    if not code:
        code = f"{secrets.randbelow(10**6):06d}"
        db.set_setting("setup_code", code)
    return code


async def setup(request: Request) -> Response:
    form = await request.form()
    ip = _ip(request)

    def create() -> str:
        if auth.has_users():
            raise DriveError("This is already set up. Sign in instead.")
        if not on_this_machine(ip):
            if auth._too_many(("setup", ip), auth.MAX_FAILS):
                raise DriveError("Too many tries. Wait five minutes, then try again.")
            if str(form.get("code", "")).strip() != setup_code():
                auth._note_fail(("setup", ip))
                raise DriveError("That setup code isn't right. It's in the window running the app.")
        password = str(form.get("password", ""))
        if password != str(form.get("again", "")):
            raise DriveError("The two passwords don't match.")
        user = auth.create_first_admin(str(form.get("name", "")), password)
        if form.get("starter"):
            for name in ("Documents", "Pictures", "Videos"):
                if not (config.FILES / name).exists():
                    files.make_folder(user, "", name)
        return auth.start_session(user)

    try:
        token = await run_in_threadpool(create)
    except DriveError as err:
        return _back("/setup", str(err))
    return _with_cookie(RedirectResponse("/", 303), token)


# Uploading ----------------------------------------------------------------


@signed_in
async def upload_begin(request: Request, user: auth.User) -> Response:
    try:
        body = await request.json()
        args = (str(body["folder"]), str(body["name"]), int(body["size"]), float(body["modified"]))
    except (ValueError, KeyError, TypeError, OverflowError):
        return JSONResponse({"error": "That upload request doesn't look right."}, 400)
    return JSONResponse(await run_in_threadpool(uploads.begin, user, *args))


@signed_in
async def upload_status(request: Request, user: auth.User) -> Response:
    return JSONResponse(await run_in_threadpool(uploads.status, user, request.path_params["id"]))


_writing: set[str] = set()


@signed_in
async def upload_piece(request: Request, user: auth.User) -> Response:
    upload_id = request.path_params["id"]
    try:
        offset = int(request.query_params["offset"])
    except (KeyError, ValueError):
        return JSONResponse({"error": "That upload request doesn't look right."}, 400)
    if upload_id in _writing:  # the previous, broken connection hasn't let go yet
        return JSONResponse({"error": "Still busy, retrying."}, 423)
    _writing.add(upload_id)
    try:
        writer = await run_in_threadpool(uploads.Writer, user, upload_id, offset)
        try:
            waiting = bytearray()
            try:
                async for data in request.stream():
                    waiting += data
                    if len(waiting) >= 1024 * 1024:
                        await run_in_threadpool(writer.write, bytes(waiting))
                        waiting.clear()
            except ClientDisconnect:
                pass  # keep what arrived
            if waiting:
                await run_in_threadpool(writer.write, bytes(waiting))
        finally:
            await run_in_threadpool(writer.close)
        return JSONResponse({"received": writer.received})
    finally:
        _writing.discard(upload_id)


@signed_in
async def upload_finish(request: Request, user: auth.User) -> Response:
    await run_in_threadpool(uploads.finish, user, request.path_params["id"])
    return JSONResponse({"done": True})


@signed_in
async def upload_cancel(request: Request, user: auth.User) -> Response:
    await run_in_threadpool(uploads.cancel, user, request.path_params["id"])
    return JSONResponse({"done": True})


# Viewing and downloading --------------------------------------------------


@signed_in
async def file(request: Request, user: auth.User) -> Response:
    rel = request.query_params.get("path", "")
    path = await run_in_threadpool(files.readable_file, user, rel)
    shown = SHOWN.get(path.suffix.lower())
    headers = {"Cache-Control": "private, no-cache"}
    if "download" in request.query_params or not shown:
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(path, media_type=kind, filename=path.name, headers=headers)
    if shown != "application/pdf":  # browsers' PDF viewers don't run inside a sandbox
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return FileResponse(
        path,
        media_type=shown,
        filename=path.name,
        content_disposition_type="inline",
        headers=headers,
    )


async def _picture(request: Request, user: auth.User, size: int) -> Response:
    rel = request.query_params.get("path", "")
    path = await run_in_threadpool(files.readable_file, user, rel)
    kind = files.kind_of(path.name)
    made = None
    if kind in ("image", "video"):
        made = await run_in_threadpool(media.picture, path, kind, size)
    if made is None:
        return Response(status_code=404)
    # The address changes whenever the file does, so the browser can keep it.
    return FileResponse(
        made, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000"}
    )


@signed_in
async def thumb(request: Request, user: auth.User) -> Response:
    return await _picture(request, user, media.THUMB)


@signed_in
async def large(request: Request, user: auth.User) -> Response:
    return await _picture(request, user, media.LARGE)


@signed_in
async def download_zip(request: Request, user: auth.User) -> Response:
    items = request.query_params.getlist("path")
    pieces = await run_in_threadpool(files.zip_items, user, items)
    name = items[0].rpartition("/")[2] if len(items) == 1 else f"{len(items)} items"
    plain = re.sub(r"[^A-Za-z0-9 ._-]", "_", name)
    return StreamingResponse(
        pieces,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{plain}.zip\"; "
            f"filename*=UTF-8''{quote(name)}.zip"
        },
    )


# Name and logo ------------------------------------------------------------


async def logo(request: Request) -> Response:
    path = config.BRAND / "logo.png"
    if not path.exists():
        return Response(status_code=404)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})


@signed_in
async def save_brand(request: Request, user: auth.User) -> Response:
    if int(request.headers.get("content-length") or 0) > brand.MAX_LOGO + 100_000:
        return _back("/settings", "That logo is over 5 MB. Use a smaller picture.")
    form = await request.form()
    upload = form.get("logo")
    picture = await upload.read() if hasattr(upload, "read") else None
    try:
        await run_in_threadpool(
            brand.save,
            user,
            str(form.get("name", "")),
            str(form.get("accent", "")),
            picture,
            bool(form.get("remove_logo")),
        )
    except DriveError as err:
        return _back("/settings", str(err))
    return _back("/settings", "Saved.")


routes = [
    Route("/api/login", login, methods=["POST"]),
    Route("/api/logout", logout, methods=["POST"]),
    Route("/api/setup", setup, methods=["POST"]),
    Route("/api/uploads", upload_begin, methods=["POST"]),
    Route("/api/uploads/{id}", upload_status, methods=["GET"]),
    Route("/api/uploads/{id}", upload_piece, methods=["PATCH"]),
    Route("/api/uploads/{id}", upload_cancel, methods=["DELETE"]),
    Route("/api/uploads/{id}/finish", upload_finish, methods=["POST"]),
    Route("/api/file", file),
    Route("/api/thumb", thumb),
    Route("/api/large", large),
    Route("/api/zip", download_zip),
    Route("/api/logo", logo),
    Route("/api/brand", save_brand, methods=["POST"]),
]
