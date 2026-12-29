"""Start the drive:        uv run run.py
Rebuild the pages:      uv run run.py build

The finished pages ship in the web folder, so starting needs no internet and no Node.
They are rebuilt by themselves when the code changes.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

WEB = ROOT / "web"
STAMP = WEB / "built-from.txt"


def fingerprint() -> str:
    """Changes whenever something that ends up in the pages changes."""
    sources = [ROOT / "rxconfig.py", ROOT / "uv.lock"]
    sources += (ROOT / "drive").rglob("*.py")
    sources += [p for p in (ROOT / "assets").rglob("*") if p.is_file()]
    digest = hashlib.sha256()
    for path in sorted(sources, key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def build() -> None:
    from drive.core import config

    subprocess.run(
        [sys.executable, "-m", "reflex", "export", "--frontend-only", "--no-zip", "--env", "prod"],
        check=True,
    )
    made = ROOT / ".web" / "build" / "client"
    # Reflex bakes one fixed address into the pages. Swap it for "wherever this page came
    # from", so any IP address, port or later an https address works without a rebuild.
    baked = re.compile(
        rf"""([`"'])(ws|http)://(?:localhost|0\.0\.0\.0):{config.PORT}(/[^`"']*)\1"""
    )

    def live(match: re.Match) -> str:
        origin = '(globalThis.location?.origin??"http://localhost")'
        if match[2] == "ws":
            origin += '.replace(/^http/,"ws")'
        return f'({origin}+"{match[3]}")'

    swapped = 0
    for script in made.rglob("*.js"):
        text, count = baked.subn(live, script.read_text(encoding="utf-8"))
        if count:
            swapped += count
            script.write_text(text, encoding="utf-8")
            packed = script.with_name(script.name + ".gz")
            if packed.exists():
                packed.write_bytes(gzip.compress(script.read_bytes(), mtime=0))
    if not swapped:
        raise SystemExit("The build finished, but the server address wasn't found in it.")

    shutil.rmtree(WEB, ignore_errors=True)
    shutil.copytree(made, WEB / "build" / "client")
    STAMP.write_text(fingerprint(), encoding="utf-8")
    print("Pages built.")


def home_ip() -> str:
    """This machine's address on the home network. Nothing is actually sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.168.255.255", 9))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def stop_with_parent() -> None:
    """In the desktop app: stop cleanly when its window quits, or if it ever crashes."""
    import signal
    import threading

    def wait() -> None:
        sys.stdin.buffer.read()
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=wait, daemon=True).start()


def serve() -> None:
    from drive.core import auth, config, db

    in_app = "DRIVE_APP" in os.environ
    if in_app:
        stop_with_parent()
    elif not STAMP.exists() or STAMP.read_text(encoding="utf-8") != fingerprint():
        print("The code changed since the pages were built. Rebuilding (this needs internet)...")
        build()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if probe.connect_ex(("127.0.0.1", config.PORT)) == 0:
            raise SystemExit(
                f"Port {config.PORT} is already in use. Is this running in another window? "
                "Otherwise pick another DRIVE_PORT in drive.env."
            )

    db.setup()
    key = config.DATA / "secret.key"
    if not key.exists():
        key.touch(mode=0o600)
        key.write_text(secrets.token_hex(32))
    os.environ["REFLEX_SECRET_KEY"] = key.read_text().strip()
    pages = WEB
    if in_app:
        # Reflex writes small files next to the pages, and the finished app must not change.
        pages = config.DATA / "pages"
        shutil.rmtree(pages, ignore_errors=True)
        shutil.copytree(WEB, pages)
    os.environ["REFLEX_WEB_WORKDIR"] = str(pages)
    os.environ["GRANIAN_WORKERS"] = "1"

    from reflex_base import constants
    from reflex_base.environment import environment

    environment.REFLEX_ENV_MODE.set(constants.Env.PROD)
    environment.REFLEX_SKIP_COMPILE.set(True)

    print("\n" + "-" * 60)
    print(f"  On this machine:    http://localhost:{config.PORT}")
    print(f"  On other devices:   http://{home_ip()}:{config.PORT}")
    if not auth.has_users():
        from drive.api import setup_code

        print(f"\n  Setup code:         {setup_code()}")
        print("  (needed only if you set it up from another device)")
    print("\n  Files are kept in:  " + str(config.FILES))
    print("  Press Ctrl+C to stop.")
    print("-" * 60 + "\n", flush=True)

    from reflex.utils.exec import run_backend_prod

    run_backend_prod(
        config.HOST, config.PORT, constants.LogLevel.WARNING, mount_frontend_compiled_app=True
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        build()
    elif not sys.argv[1:]:
        serve()
    else:
        raise SystemExit(__doc__)
