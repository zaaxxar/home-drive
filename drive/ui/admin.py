"""Trash, people, activity, settings and account pages."""

from __future__ import annotations

import reflex as rx

from ..core import brand, config
from ..state import App
from .parts import (
    access_dialog,
    button,
    dialog,
    dialog_buttons,
    logo,
    note,
    plain_form,
    shell,
    text_field,
)

el = rx.el


# Trash --------------------------------------------------------------------


def trash_page() -> rx.Component:
    def line(row) -> rx.Component:
        return el.li(
            rx.cond(row.is_dir, rx.icon("folder", size=20), rx.icon("file", size=20)),
            el.div(
                el.strong(row.name),
                el.span("From " + row.where + ". Deleted by " + row.note, class_name="quiet"),
                class_name="card-text",
            ),
            el.span(row.size, class_name="quiet only-computer"),
            el.div(
                button("Restore", on_click=App.restore(row.id)),
                rx.cond(
                    App.is_admin,
                    button("Erase", kind="quiet", on_click=App.ask_erase(row.id, row.name)),
                ),
                class_name="card-buttons",
            ),
            class_name="card-line",
            key=row.id,
        )

    return shell(
        el.div(
            el.h1("Trash"),
            rx.cond(
                App.is_admin & (App.trash.length() > 0),
                button("Empty trash", on_click=App.ask_erase_all),
            ),
            class_name="title-row spread",
        ),
        el.p(f"Things stay here for {config.TRASH_DAYS} days, then they're erased.", class_name="quiet"),
        rx.cond(
            App.trash.length() > 0,
            el.ul(rx.foreach(App.trash, line), class_name="card-list"),
            el.div(
                el.h2("The trash is empty"),
                el.p("Deleted files show up here so you can bring them back."),
                class_name="empty",
            ),
        ),
        dialogs=(
            dialog(
                "erase",
                "Erase " + App.dialog_title + "?",
                el.p("This can't be undone."),
                dialog_buttons(button("Erase for good", kind="danger", on_click=App.erase)),
            ),
        ),
    )


# People -------------------------------------------------------------------


def people_page() -> rx.Component:
    def line(p) -> rx.Component:
        return el.li(
            el.span(p.name[0].upper(), class_name="me small", aria_hidden=True),
            el.div(
                el.strong(p.name, rx.cond(p.is_me, " (you)", "")),
                el.span(p.note, class_name="quiet"),
                class_name="card-text",
            ),
            el.div(
                rx.cond(
                    p.is_admin,
                    rx.fragment(),
                    button("Folders", on_click=App.ask_person_access(p.id)),
                ),
                rx.dropdown_menu.root(
                    rx.dropdown_menu.trigger(
                        el.button(
                            rx.icon("ellipsis", size=20),
                            class_name="btn btn-icon",
                            type="button",
                            aria_label="Options for " + p.name,
                        )
                    ),
                    rx.dropdown_menu.content(
                        rx.cond(
                            p.is_admin,
                            rx.dropdown_menu.item("Make a user", on_click=App.set_role(p.id, "user")),
                            rx.dropdown_menu.item("Make an admin", on_click=App.set_role(p.id, "admin")),
                        ),
                        rx.dropdown_menu.item(
                            "Set a new password", on_click=App.ask_reset(p.id, p.name)
                        ),
                        rx.dropdown_menu.item("Remove", on_click=App.ask_remove(p.id, p.name)),
                        class_name="menu",
                        align="end",
                    ),
                ),
                class_name="card-buttons",
            ),
            class_name="card-line",
            key=p.id,
        )

    password_hint = f"At least {config.MIN_PASSWORD} characters. They can change it later."
    return shell(
        el.div(
            el.h1("People"),
            button("Add a person", kind="main", on_click=App.ask_add_person),
            class_name="title-row spread",
        ),
        el.ul(rx.foreach(App.persons, line), class_name="card-list"),
        dialogs=(
            dialog(
                "add_person",
                "Add a person",
                el.form(
                    text_field("Name", "name", "They sign in with this.", auto_complete="off", max_length=40),
                    text_field("Password", "password", password_hint, type="text", auto_complete="off"),
                    el.fieldset(
                        el.legend("Role", class_name="field-label"),
                        el.label(
                            el.input(type="radio", name="role", value="user", default_checked=True),
                            el.span(el.strong("User"), " uses the folders you choose next"),
                            class_name="choice",
                        ),
                        el.label(
                            el.input(type="radio", name="role", value="admin"),
                            el.span(el.strong("Admin"), " opens everything and manages people"),
                            class_name="choice",
                        ),
                        class_name="field",
                    ),
                    dialog_buttons(button("Add person", kind="main", type="submit")),
                    on_submit=App.add_person,
                ),
            ),
            dialog(
                "reset",
                "New password for " + App.dialog_title,
                el.form(
                    text_field("New password", "password", password_hint, type="text", auto_complete="off"),
                    el.p("They'll be signed out on every device.", class_name="quiet"),
                    dialog_buttons(button("Set password", kind="main", type="submit")),
                    on_submit=App.reset_password,
                ),
            ),
            dialog(
                "remove",
                "Remove " + App.dialog_title + "?",
                el.p("They won't be able to sign in. Files they added stay where they are."),
                dialog_buttons(button("Remove", kind="danger", on_click=App.remove_person)),
            ),
            access_dialog(),
        ),
    )


# Activity -----------------------------------------------------------------


def activity_page() -> rx.Component:
    return shell(
        el.h1("Activity"),
        el.ol(
            rx.foreach(
                App.log_rows,
                lambda r: el.li(
                    el.span(el.strong(r.who), " ", r.text, class_name="log-text"),
                    el.time(r.when, class_name="quiet"),
                ),
            ),
            class_name="log",
        ),
        rx.cond(
            App.log_more, el.div(button("Show more", on_click=App.more_log), class_name="more")
        ),
    )


# Settings -----------------------------------------------------------------


def swatch_choice(name: str, color: str) -> rx.Component:
    return el.label(
        el.input(type="radio", name="accent", value=name, default_checked=App.accent == name),
        el.span(style={"background": color}, class_name="dot"),
        name.capitalize(),
        class_name="choice swatch-choice",
    )


def settings_page() -> rx.Component:
    return shell(
        el.h1("Settings"),
        note(),
        el.section(
            el.h2("Name and logo"),
            el.div(logo(), class_name="logo-preview"),
            plain_form(
                text_field(
                    "Name",
                    "name",
                    "Shown on the sign-in page, in the corner and on the browser tab.",
                    default_value=App.brand_name,
                    max_length=40,
                    auto_complete="off",
                ),
                text_field(
                    "Logo",
                    "logo",
                    "PNG or JPG, up to 5 MB. It replaces the name in the corner.",
                    type="file",
                    accept="image/png,image/jpeg,image/webp",
                ),
                rx.cond(
                    App.brand_logo != "",
                    el.label(
                        el.input(type="checkbox", name="remove_logo", value="1"),
                        el.span("Remove the current logo"),
                        class_name="choice",
                    ),
                ),
                el.fieldset(
                    el.legend("Color", class_name="field-label"),
                    el.div(
                        *[swatch_choice(n, c) for n, c in brand.ACCENTS.items()], class_name="swatches"
                    ),
                    class_name="field",
                ),
                button("Save", kind="main", type="submit"),
                action="/api/brand",
                files=True,
                key=App.brand_name + App.accent,
            ),
            class_name="panel",
        ),
        el.section(
            el.h2("Backup drive"),
            el.p(
                "Keeps a second copy of every file on another drive, so one broken disk doesn't "
                "take your files with it. Deleted files stay on the backup for 30 days.",
                class_name="quiet",
            ),
            el.p(
                el.span(class_name="lamp lamp-" + App.backup_state),
                App.backup_text,
                class_name="backup-state",
                role="status",
            ),
            rx.cond(
                App.backup_same_disk,
                el.p(
                    "This folder is on the same disk as your files, so it won't help if that disk "
                    "breaks. Pick a folder on a different drive.",
                    class_name="warning",
                ),
            ),
            el.form(
                text_field(
                    "Folder on the backup drive",
                    "path",
                    "On the machine running this app. For example E:\\ or /media/backup. "
                    "Leave empty to turn the backup off.",
                    default_value=App.backup_path,
                    auto_complete="off",
                    spell_check=False,
                ),
                el.div(
                    button("Save", kind="main", type="submit"),
                    rx.cond(
                        App.backup_path != "",
                        button(
                            "Back up now",
                            on_click=App.back_up_now(False),
                            disabled=App.backup_state == "copying",
                        ),
                    ),
                    rx.cond(
                        App.backup_state == "held",
                        button("Let the backup catch up", on_click=App.back_up_now(True)),
                    ),
                    class_name="button-row",
                ),
                on_submit=App.save_backup,
                key=App.backup_path,
            ),
            class_name="panel",
        ),
        el.section(
            el.h2("Where files are kept"),
            el.p("These are normal folders. You can open them on the machine itself."),
            el.code(App.files_location, class_name="path"),
            el.p(App.space_text, class_name="quiet"),
            class_name="panel",
        ),
    )


# Account ------------------------------------------------------------------


def account_page() -> rx.Component:
    return shell(
        el.h1("Your account"),
        el.p(
            "Signed in as ",
            el.strong(App.my_name),
            rx.cond(App.is_admin, ", an admin.", "."),
        ),
        el.section(
            el.h2("Change your password"),
            el.form(
                text_field("Current password", "current", type="password", auto_complete="current-password"),
                text_field(
                    "New password",
                    "new",
                    f"At least {config.MIN_PASSWORD} characters.",
                    type="password",
                    auto_complete="new-password",
                ),
                text_field("New password again", "again", type="password", auto_complete="new-password"),
                button("Change password", kind="main", type="submit"),
                on_submit=App.change_password,
                reset_on_submit=True,
            ),
            class_name="panel",
        ),
    )
