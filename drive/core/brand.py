"""The product's name, logo and color. All of it belongs to the admin."""

from __future__ import annotations

import io

from PIL import Image, ImageOps

from . import config, db
from .auth import User, require_admin
from .errors import DriveError

PLACEHOLDER = "Please type a name or upload logo"

# Each one is dark enough for white text.
ACCENTS = {
    "pine": "#1f5f4a",
    "ink": "#2b4a6f",
    "plum": "#6b3a63",
    "brick": "#9a3f2d",
    "teal": "#17616b",
    "slate": "#3d4a52",
}
MAX_LOGO = 5 * 1024 * 1024


def current() -> dict[str, str]:
    accent = db.get_setting("accent", "pine")
    logo = config.BRAND / "logo.png"
    return {
        "name": db.get_setting("name"),
        "logo": f"/api/logo?v={int(logo.stat().st_mtime * 1000)}" if logo.exists() else "",
        "accent": accent if accent in ACCENTS else "pine",
    }


def save(by: User, name: str, accent: str, logo: bytes | None, remove_logo: bool) -> None:
    require_admin(by)
    name = " ".join(name.split())
    if len(name) > 40:
        raise DriveError("Keep the name under 40 characters.")
    if accent not in ACCENTS:
        raise DriveError("Pick one of the colors.")
    target = config.BRAND / "logo.png"
    if logo:
        if len(logo) > MAX_LOGO:
            raise DriveError("That logo is over 5 MB. Use a smaller picture.")
        try:
            # Redrawing it as a PNG drops anything hidden inside the uploaded file.
            with Image.open(io.BytesIO(logo)) as image:
                clean = ImageOps.exif_transpose(image).convert("RGBA")
                clean.thumbnail((800, 400))
                temp = config.BRAND / "logo.tmp"
                clean.save(temp, "PNG")
        except Exception as err:
            raise DriveError("That logo can't be read. Use a PNG or JPG picture.") from err
        temp.replace(target)
    elif remove_logo:
        target.unlink(missing_ok=True)
    db.set_setting("name", name)
    db.set_setting("accent", accent)
    db.log(by.name, "branding_changed", name)
