"""Pieces shared by every page: logo, sidebar, top bar, dialogs."""

from __future__ import annotations

import reflex as rx
from reflex_components_core.core.banner import has_too_many_connection_errors

from ..core import brand
from ..state import App

el = rx.el


def logo(extra: str = "") -> rx.Component:
    """The admin's logo or name. Until there is one, a prompt sits in its place."""
    return rx.cond(
        App.brand_logo != "",
        el.img(
            src=App.brand_logo,
            alt=rx.cond(App.brand_name != "", App.brand_name, "Logo"),
            class_name=f"logo-image {extra}",
        ),
        rx.cond(
            App.brand_name != "",
            el.span(App.brand_name, class_name=f"logo-name {extra}"),
            el.span(brand.PLACEHOLDER, class_name=f"logo-empty {extra}"),
        ),
    )


def logo_link(extra: str = "") -> rx.Component:
    """Goes home, or to the naming form while an admin still has to pick a name."""
    unnamed = (App.brand_logo == "") & (App.brand_name == "") & App.is_admin
    return rx.link(
        logo(extra),
        href=rx.cond(unnamed, "/settings", "/"),
        class_name="logo-link",
        underline="none",
    )


def button(*children, kind: str = "plain", **props) -> rx.Component:
    props.setdefault("type", "button")
    return el.button(*children, class_name=f"btn btn-{kind}", **props)


class _PlainForm(rx.el.Div):
    """A normal web form. Reflex's own form always stops the browser from sending it."""

    tag = "form"


def plain_form(*children, action: str, files: bool = False, **props) -> rx.Component:
    attrs = {"action": action, "method": "post"}
    if files:
        attrs["encType"] = "multipart/form-data"
    return _PlainForm.create(*children, custom_attrs=attrs, **props)


def text_field(label: str, name: str, hint: str = "", **props) -> rx.Component:
    return el.label(
        el.span(label, class_name="field-label"),
        el.input(name=name, id=f"f-{name}", class_name="input", **props),
        el.span(hint, class_name="field-hint") if hint else rx.fragment(),
        class_name="field",
    )


def note() -> rx.Component:
    return rx.cond(App.note != "", el.p(App.note, class_name="note", role="status"))


def dialog(name: str, title, *body, wide: bool = False) -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(title, class_name="dialog-title"),
            *body,
            class_name="dialog wide" if wide else "dialog",
            aria_describedby=rx.Var("undefined"),
        ),
        open=App.dialog == name,
        on_open_change=App.dialog_changed,
    )


def dialog_buttons(*children) -> rx.Component:
    return el.div(
        button("Cancel", on_click=App.close_dialog), *children, class_name="dialog-buttons"
    )


def add_menu(trigger: rx.Component) -> rx.Component:
    """New folder and uploads. The upload items are picked up by assets/app.js."""
    in_folder = App.path != ""
    return rx.dropdown_menu.root(
        rx.dropdown_menu.trigger(trigger),
        rx.dropdown_menu.content(
            rx.cond(
                in_folder & App.can_write,
                rx.fragment(
                    rx.dropdown_menu.item(
                        rx.icon("upload", size=18), "Upload files", custom_attrs={"data-pick": "files"}
                    ),
                    rx.dropdown_menu.item(
                        rx.icon("folder-up", size=18),
                        "Upload a folder",
                        class_name="only-computer",
                        custom_attrs={"data-pick": "folder"},
                    ),
                ),
                rx.dropdown_menu.item(
                    rx.icon("upload", size=18),
                    rx.cond(
                        in_folder,
                        "You can't add files here",
                        "Open a folder to upload files",
                    ),
                    disabled=True,
                ),
            ),
            rx.cond(
                rx.cond(in_folder, App.can_write & App.can_read, App.is_admin),
                rx.dropdown_menu.item(
                    rx.icon("folder-plus", size=18), "New folder", on_click=App.ask_new_folder
                ),
            ),
            class_name="menu",
        ),
    )


def nav_link(label: str, icon: str, href: str) -> rx.Component:
    return rx.link(
        rx.icon(icon, size=18),
        label,
        href=href,
        underline="none",
        class_name=rx.cond(App.router.url.path == href, "nav-item here", "nav-item"),
    )


def spot_link(spot) -> rx.Component:
    here = (App.path == spot.name) | App.path.startswith(spot.name + "/")
    return rx.link(
        el.span(class_name="swatch stock-" + spot.color.to_string()),
        el.span(spot.name, class_name="nav-name"),
        href=spot.href,
        underline="none",
        class_name=rx.cond(
            here & (App.router.url.path == "/"), "nav-item here", "nav-item"
        ),
    )


def sidebar() -> rx.Component:
    return el.aside(
        el.div(logo_link(), class_name="side-logo"),
        rx.cond(
            App.router.url.path == "/",
            add_menu(
                el.button(rx.icon("plus", size=20), "Add", class_name="btn btn-main add", type="button")
            ),
        ),
        el.nav(
            rx.link(
                rx.icon("house", size=18),
                "Home",
                href="/",
                underline="none",
                class_name=rx.cond(
                    (App.router.url.path == "/") & (App.path == "") & (App.query == ""),
                    "nav-item here",
                    "nav-item",
                ),
            ),
            rx.foreach(App.spots, spot_link),
            class_name="nav folders",
            aria_label="Folders",
        ),
        el.nav(*more_links(), class_name="nav lower", aria_label="More"),
        space(),
        class_name="side",
    )


def more_links() -> list[rx.Component]:
    return [
        nav_link("Trash", "trash-2", "/trash"),
        rx.cond(
            App.is_admin,
            rx.fragment(
                nav_link("People", "users", "/people"),
                nav_link("Activity", "history", "/activity"),
                nav_link("Settings", "settings", "/settings"),
            ),
        ),
    ]


def space() -> rx.Component:
    return el.div(
        el.div(
            el.div(style={"width": App.space_percent.to_string() + "%"}, class_name="meter-fill"),
            class_name="meter",
        ),
        el.span(App.space_text),
        class_name="space",
    )


def account_menu() -> rx.Component:
    return rx.dropdown_menu.root(
        rx.dropdown_menu.trigger(
            el.button(
                App.my_initial, class_name="me", type="button", aria_label="Your account"
            )
        ),
        rx.dropdown_menu.content(
            rx.dropdown_menu.item(App.my_name, disabled=True),
            rx.dropdown_menu.item("Your account", on_click=rx.redirect("/account")),
            rx.dropdown_menu.item(
                "Sign out", on_click=rx.call_script("document.getElementById('sign-out').submit()")
            ),
            class_name="menu",
            align="end",
        ),
    )


def top_bar() -> rx.Component:
    return el.header(
        el.div(logo_link("small"), class_name="only-phone top-logo"),
        el.form(
            rx.icon("search", size=18),
            el.input(
                name="q",
                type="search",
                placeholder="Search by name",
                aria_label="Search by name",
                default_value=App.query,
                key=App.query,
                auto_complete="off",
                enter_key_hint="search",
            ),
            on_submit=App.search,
            class_name="search",
            role="search",
        ),
        account_menu(),
        plain_form(id="sign-out", action="/api/logout", hidden=True),
        class_name="top",
    )


def phone_bar() -> rx.Component:
    return el.nav(
        rx.link(
            rx.icon("house", size=22), el.span("Home"), href="/", underline="none", class_name="tab-link"
        ),
        rx.cond(
            App.router.url.path == "/",
            add_menu(
                el.button(
                    rx.icon("plus", size=26), class_name="phone-add", type="button", aria_label="Add"
                )
            ),
        ),
        rx.dropdown_menu.root(
            rx.dropdown_menu.trigger(
                el.button(
                    rx.icon("menu", size=22), el.span("More"), class_name="tab-link", type="button"
                )
            ),
            rx.dropdown_menu.content(
                rx.dropdown_menu.item("Trash", on_click=rx.redirect("/trash")),
                rx.cond(
                    App.is_admin,
                    rx.fragment(
                        rx.dropdown_menu.item("People", on_click=rx.redirect("/people")),
                        rx.dropdown_menu.item("Activity", on_click=rx.redirect("/activity")),
                        rx.dropdown_menu.item("Settings", on_click=rx.redirect("/settings")),
                    ),
                ),
                class_name="menu",
                align="end",
            ),
        ),
        class_name="phone-bar only-phone",
        aria_label="Main",
    )


def offline_message() -> rx.Component:
    """Replaces Reflex's own message, which shows a raw server address."""
    return rx.cond(
        has_too_many_connection_errors,
        el.div("Can't reach the drive. Check your Wi-Fi. This page reconnects by itself.", id="offline", role="alert"),
    )


def accent_style() -> rx.Component:
    return el.style(":root{--accent:" + App.accent_hex + "}")


def shell(*content, dialogs: tuple = ()) -> rx.Component:
    return rx.fragment(
        accent_style(),
        rx.cond(
            App.ready,
            el.div(
                sidebar(),
                el.div(top_bar(), el.main(*content, class_name="content"), class_name="main"),
                phone_bar(),
                *dialogs,
                class_name="shell",
            ),
            el.div(class_name="loading", aria_label="Loading"),
        ),
    )


def access_dialog() -> rx.Component:
    def line(row) -> rx.Component:
        return el.div(
            el.span(row.label, class_name="access-name"),
            rx.cond(
                row.locked,
                el.span("Admin, always both", class_name="quiet access-both"),
                rx.fragment(
                    el.label(
                        el.input(
                            type="checkbox",
                            checked=row.read,
                            on_change=App.flip_access(row.key, "read"),
                        ),
                        "View",
                    ),
                    el.label(
                        el.input(
                            type="checkbox",
                            checked=row.write,
                            on_change=App.flip_access(row.key, "write"),
                        ),
                        "Add and change",
                    ),
                ),
            ),
            class_name="access-row",
        )

    return dialog(
        "access",
        App.dialog_title,
        el.p(
            "Changes apply right away. With only “Add and change” ticked, someone can drop "
            "files in but not see what's there.",
            class_name="quiet",
        ),
        rx.cond(
            App.access_rows.length() > 0,
            el.div(rx.foreach(App.access_rows, line), class_name="access-list"),
            el.p("There are no main folders yet. Make one from Home first."),
        ),
        el.div(button("Done", kind="main", on_click=App.close_dialog), class_name="dialog-buttons"),
        wide=True,
    )
