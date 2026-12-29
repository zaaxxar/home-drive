"""The desktop app: a small window that runs the drive and shows its address.

Files and settings live in the "Home Drive" folder in the person's home folder, never
inside the app, so replacing the app with a newer one keeps everything.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import font, ttk

NAME = "Home Drive"
ROOT = Path(__file__).resolve().parents[1]
FOLDER = Path(os.environ.get("DRIVE_HOME", Path.home() / NAME))
SETTINGS = FOLDER / "drive.env"
MAC = sys.platform == "darwin"
LOG = (Path.home() / "Library" / "Logs" if MAC else FOLDER) / f"{NAME}.log"


def in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def setting(name: str) -> str:
    text = SETTINGS.read_text(encoding="utf-8") if SETTINGS.exists() else ""
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip().strip("\"'")
    return ""


def data_folder() -> Path:
    return Path(setting("DRIVE_DATA") or FOLDER).expanduser()


def prepare() -> int:
    """Make the folder on the first run, and settle on a port that stays the same."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    if port := setting("DRIVE_PORT"):
        return int(port)
    port = next((p for p in (8080, 8180, 8280, 8380, 8480) if not in_use(p)), 8580)
    with SETTINGS.open("a", encoding="utf-8") as file:
        file.write(f"# The number at the end of the address.\nDRIVE_PORT={port}\n")
    return port


def home_ip() -> str:
    """This computer's address on the home network. Nothing is actually sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.168.255.255", 9))
            return probe.getsockname()[0]
        except OSError:
            return ""


class Server:
    def __init__(self, port: int) -> None:
        self.port = port
        LOG.parent.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "DRIVE_APP": "1",
            "DRIVE_SETTINGS": str(SETTINGS),
            "DRIVE_DATA": str(data_folder()),
            "PYTHONUNBUFFERED": "1",
        }
        with LOG.open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [os.environ.get("DRIVE_PYTHON", sys.executable), str(ROOT / "run.py")],
                cwd=ROOT,
                env=env,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        if MAC:
            # A sleeping computer can't share files. This only applies while plugged in.
            subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(self.process.pid)])

    def stopped(self) -> bool:
        return self.process.poll() is not None

    def ready(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=1):
                return True
        except (urllib.error.URLError, OSError):
            return False

    def stop(self) -> None:
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()


class Window:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(NAME)
        self.root.resizable(False, False)
        self.server: Server | None = None
        self.port = 0
        self.up = False
        self.problem = ""

        box = ttk.Frame(self.root, padding=24)
        box.grid()
        big = font.nametofont("TkDefaultFont").copy()
        big.configure(size=18, weight="bold")
        self.status = ttk.Label(box, text="Starting...", font=big)
        self.status.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 14))

        self.links = {}
        for row, (key, label) in enumerate(
            (("here", "On this computer"), ("away", "On phones and other computers")), start=1
        ):
            ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", padx=(0, 18), pady=4)
            link = ttk.Entry(box, width=30, state="readonly")
            link.grid(row=row, column=1, pady=4)
            ttk.Button(box, text="Copy", width=6, command=lambda k=key: self.copy(k)).grid(
                row=row, column=2, padx=(8, 0)
            )
            self.links[key] = link

        buttons = ttk.Frame(box)
        buttons.grid(row=3, column=0, columnspan=3, sticky="w", pady=(16, 14))
        self.open_button = ttk.Button(
            buttons, text="Open in browser", command=self.open, state="disabled", default="active"
        )
        self.open_button.grid(row=0, column=0)
        ttk.Button(buttons, text="Show files", command=self.show_files).grid(row=0, column=1, padx=8)
        ttk.Button(buttons, text="Quit", command=self.quit).grid(row=0, column=2)

        self.hint = ttk.Label(
            box,
            wraplength=520,
            justify="left",
            text="You can close this window and the drive keeps running. Quitting stops it for "
            "everyone. The computer stays awake while it's plugged in and open.",
        )
        self.hint.grid(row=4, column=0, columnspan=3, sticky="w")

        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw if MAC else self.quit)
        if MAC:
            self.root.createcommand("::tk::mac::ReopenApplication", self.root.deiconify)
            self.root.createcommand("::tk::mac::Quit", self.quit)
        self.root.after(50, self.start)

    def fill(self, key: str, text: str) -> None:
        link = self.links[key]
        if link.get() != text:
            link.configure(state="normal")
            link.delete(0, "end")
            link.insert(0, text)
            link.configure(state="readonly")

    def start(self) -> None:
        try:
            self.port = prepare()
            if in_use(self.port):
                self.fail(
                    f"Port {self.port} is already in use",
                    f"Quit whatever else uses it, or change DRIVE_PORT in {SETTINGS}, then open "
                    "this app again.",
                )
                return
            self.server = Server(self.port)
        except (OSError, ValueError) as err:
            self.fail("It couldn't start", f"{err}. Check the settings in {SETTINGS}.")
            return
        self.check()

    def fail(self, title: str, text: str) -> None:
        self.up, self.problem = False, title
        self.status.configure(text=title)
        self.hint.configure(text=text)
        self.open_button.configure(state="disabled")
        self.root.deiconify()

    def check(self) -> None:
        """Keep the window honest: is it running, and has the address changed?"""
        if self.server.stopped():
            self.fail("It stopped", f"Quit and open this app again. Details are in {LOG}.")
            return
        if not self.up and self.server.ready():
            self.up = True
            self.status.configure(text="Running")
            self.open_button.configure(state="normal")
            self.open()
        if self.up:
            ip = home_ip()
            self.fill("here", f"http://localhost:{self.port}")
            self.fill("away", f"http://{ip}:{self.port}" if ip else "Not connected to a network")
        self.root.after(3000 if self.up else 400, self.check)

    def open(self) -> None:
        webbrowser.open(f"http://localhost:{self.port}")

    def copy(self, key: str) -> None:
        if text := self.links[key].get():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def show_files(self) -> None:
        folder = data_folder() / "files"
        folder.mkdir(parents=True, exist_ok=True)
        if MAC:
            subprocess.Popen(["/usr/bin/open", str(folder)])
        else:
            webbrowser.open(folder.as_uri())

    def quit(self) -> None:
        self.status.configure(text="Stopping...")
        self.root.update_idletasks()
        if self.server:
            self.server.stop()
        self.root.destroy()


if __name__ == "__main__":
    Window().root.mainloop()
