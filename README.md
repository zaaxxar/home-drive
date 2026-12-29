# Home drive

A private file drive for a home network, like having your own Google Drive on a computer you
own. Built with Python and [Reflex](https://reflex.dev). Nothing is stored with an outside company.

![Home page with five color-coded folders](docs/home.png)

| Inside a folder | Who can use what | On a phone |
|---|---|---|
| ![Photos and documents in a folder](docs/folder.png) | ![List of people and the folders each can use](docs/people.png) | <img src="docs/phone.png" alt="The same folder on a phone" width="180"> |

## What it does

- **Access per folder.** Each person can view, view and change, or only drop files in.
- **Uploads that survive a bad connection.** Files go up in pieces and pick up where they left off.
- **Real folders on disk.** Files are kept as normal files, so they're usable without the app.
- **Backup to a second drive**, with deleted and replaced files kept for 30 days.
- **Trash, previews, search and an activity log.**
- **Your own name and logo** on every page.
- Runs on Windows, Mac or Linux, and can be packaged as a Mac app.

## How it's built

- **Access rules live in one place.** `drive/core` checks permissions itself and holds no web
  code, so no page or address can skip them.
- **SQLite** holds accounts, access and activity. Passwords are hashed with scrypt, and too many
  wrong tries mean a five-minute wait.
- **Only home-network addresses get in** (`drive/guard.py`).
- **74 automated tests** cover access, uploads, backup and the web side: `uv run pytest`

I designed and directed this project and used AI coding agents to write the code.

## Start it

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/). It fetches Python and everything else.
2. Windows: double-click `start.bat`. Mac or Linux: run `./start.sh`.
3. Open the address it prints. Set it up on the same machine, or use the setup code it prints.
4. On a phone, open the "On other devices" address while on your Wi-Fi.

The first start downloads the Python packages. After that it runs without internet.

If other devices can't connect, allow Python through the machine's firewall on **private**
networks. Ask your router to always give this machine the same address, or the link will change.

### Or use the Mac app

`Home Drive.app` (Apple silicon, macOS 12 or later) has everything inside, so it needs no uv
and no internet. Move it to Applications and open it. Files and settings live in the
"Home Drive" folder in your home folder, so you can replace the app with a newer one.
In that folder, `drive.env` holds the settings described below.

To build it: `uv run --with ziglang desktop/build_mac.py OUTPUT_FOLDER`

## Who can do what

| | Open | Add, rename, move, delete | Main folders, people, settings |
|---|---|---|---|
| Admin | everything | everything | yes |
| User: View | that folder | no | no |
| User: View + Add and change | that folder | that folder | no |
| User: Add and change only | no | can only drop files in | no |

Access is set on main folders and covers everything inside them.

## Where things are

    data/files/     your files, as normal folders
    data/trash/     deleted things, erased after 30 days
    data/drive.db   accounts, access and activity

To use another disk or port, copy `drive.env.example` to `drive.env` and edit it.
You can also drop folders straight into `data/files`. Admins see them right away.

## Backup drive

Turn it on under Settings with a folder on a second disk. Changes are copied after about
a minute, and everything is checked every hour. Deleted or replaced files stay in
`home-drive-backup/removed` for 30 days.

To recover on a new machine: stop the app, copy `home-drive-backup/files` to `data/files`,
`home-drive-backup/app/drive.db` to `data/drive.db` and `home-drive-backup/app/brand` to
`data/brand`, then start it.

## Start with the machine

- Windows: Task Scheduler, "At log on", action `start.bat`.
- Linux: a systemd service with `ExecStart=/path/to/home-drive/start.sh` and `Restart=always`.
- Mac: add `start.sh` as a login item through an Automator app or launchd.

## Safety

- Only home-network addresses get in. Don't forward a router port to this app.
- Traffic is plain http, so anyone who can already spy on your Wi-Fi could read it.
  Add encryption before using it outside the home. Tailscale does that without opening a port:
  install it on both ends and set `DRIVE_EXTRA_NETWORKS=100.64.0.0/10`.

## For developers

    drive/core/    files, access, uploads, backup. No web code; checks access itself.
    drive/api.py   sign-in, upload, download and picture addresses
    drive/guard.py home-network check
    drive/state.py page state and actions (Reflex)
    drive/ui/      pages (Reflex)
    assets/        styles and the upload script
    desktop/       the Mac app: its window, launcher and build script
    web/           the built pages. `uv run run.py build` remakes them.

    uv run pytest

Starting after a code change rebuilds the pages, which needs internet.

## Use of this code

This is here as a portfolio project. No license is granted to reuse or resell it.
