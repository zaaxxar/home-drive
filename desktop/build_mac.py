"""Builds "Home Drive.app" for Apple silicon Macs. Runs on Mac or Linux.

    uv run --with ziglang desktop/build_mac.py OUTPUT_FOLDER

Signing: uses `codesign` on a Mac, or `rcodesign` when it's on the PATH elsewhere.
The signature is a local one, not from a paid Apple developer account.
"""

from __future__ import annotations

import compileall
import plistlib
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
NAME, VERSION, PYTHON = "Home Drive", "1.0.0", "3.13"
TARGET = f"cpython-{PYTHON}-macos-aarch64-none"
SKIP = shutil.ignore_patterns(
    "__pycache__", "test", "tests", "idlelib", "turtledemo", "ensurepip", "pkgconfig", "*.a",
    "site-packages", "config-*",
)  # fmt: skip


def run(*command: object) -> str:
    return subprocess.run(
        [str(c) for c in command], check=True, capture_output=True, text=True
    ).stdout.strip()


def build(out: Path) -> Path:
    app = out / f"{NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    resources = app / "Contents" / "Resources"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    resources.mkdir()

    pythons = out / "python-download"
    run("uv", "python", "install", TARGET, "--no-bin", "--install-dir", pythons)
    source = next(p for p in pythons.glob("cpython-3.13.*macos-aarch64*") if not p.is_symlink())
    home = resources / "python"
    shutil.copytree(source / "lib", home / "lib", ignore=SKIP)
    (home / "bin").mkdir()
    shutil.copy2(source / "bin" / f"python{PYTHON}", home / "bin")

    needs = out / "requirements.txt"
    run("uv", "export", "--project", ROOT, "--no-dev", "--locked", "--quiet", "-o", needs)
    run(
        "uv", "pip", "install", "--python-platform", "aarch64-apple-darwin",
        "--python-version", PYTHON, "--only-binary", ":all:", "--no-compile", "--link-mode", "copy",
        "--target", home / "lib" / f"python{PYTHON}" / "site-packages", "-r", needs,
    )  # fmt: skip

    code = resources / "app"
    for name in ("drive", "web", "desktop"):
        shutil.copytree(ROOT / name, code / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("run.py", "rxconfig.py", "README.md"):
        shutil.copy2(ROOT / name, code / name)

    # Compiled ahead of time, because the finished app can't write into itself.
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("Run this with Python 3.13, the version that goes into the app.")
    compileall.compile_dir(
        resources, quiet=2, workers=0,
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        stripdir=str(resources),
    )  # fmt: skip

    Image.open(ROOT / "desktop" / "icon.png").save(resources / "icon.icns")
    info = {
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundleIdentifier": "home.drive.desktop",
        "CFBundleExecutable": NAME,
        "CFBundleIconFile": "icon",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.utilities",
        "NSHighResolutionCapable": True,
        "NSRemovableVolumesUsageDescription": "To copy your files to the backup drive you picked.",
        "NSNetworkVolumesUsageDescription": "To copy your files to the backup drive you picked.",
        "NSLocalNetworkUsageDescription": "To share your files with devices in your home.",
    }
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    run(
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-macos.12.0", "-O2", "-s",
        "-o", app / "Contents" / "MacOS" / NAME, ROOT / "desktop" / "launcher.c",
    )  # fmt: skip

    if shutil.which("codesign"):
        run("codesign", "--force", "--deep", "--sign", "-", app)
    else:
        run("rcodesign", "sign", app)
    return app


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    print(build(folder))
