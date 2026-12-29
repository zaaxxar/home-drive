"""Home, folders, search results and the viewer."""

from __future__ import annotations

import reflex as rx

from ..core import config
from ..state import App
from .parts import access_dialog, button, dialog, dialog_buttons, shell, text_field

el = rx.el


def folder_art(color, peek=None) -> rx.Component:
    """A card-stock file folder, with the newest pictures sticking out of it."""
    return el.span(
        el.span(class_name="folder-back"),
        el.span(
            rx.foreach(peek, lambda src: el.img(src=src, alt="", loading="lazy", class_name="thumb")),
            class_name="folder-peek",
        )
        if peek is not None
        else rx.fragment(),
        el.span(class_name="folder-front"),
        class_name="folder-art stock-" + color.to_string(),
        aria_hidden=True,
    )


def spot_card(spot) -> rx.Component:
    return rx.link(
        folder_art(spot.color, spot.peek),
        el.span(
            el.span(spot.name, class_name="spot-name"),
            rx.cond(spot.note != "", el.span(spot.note, class_name="spot-note")),
            class_name="spot-label",
        ),
        href=spot.href,
        underline="none",
        class_name="spot",
    )


def home() -> rx.Component:
    return rx.cond(
        App.spots.length() > 0,
        el.div(rx.foreach(App.spots, spot_card), class_name="spots"),
        rx.cond(
            App.is_admin,
            el.div(
                el.h2("Make your first folder"),
                el.p("Start with something like Pictures or Christmas 2026, then choose who can use it."),
                button("New folder", kind="main", on_click=App.ask_new_folder),
                class_name="empty",
            ),
            el.div(
                el.h2("Nothing shared with you yet"),
                el.p("Ask an admin to give you access to a folder."),
                class_name="empty",
            ),
        ),
    )


def kind_icon(kind, size: int) -> rx.Component:
    return rx.match(
        kind,
        ("image", rx.icon("image", size=size)),
        ("video", rx.icon("film", size=size)),
        ("audio", rx.icon("music", size=size)),
        ("archive", rx.icon("file-archive", size=size)),
        ("sheet", rx.icon("file-spreadsheet", size=size)),
        ("other", rx.icon("file", size=size)),
        rx.icon("file-text", size=size),
    )


def picture(row, size: int) -> rx.Component:
    """The thumbnail sits on top of the icon, so a missing one leaves the icon showing."""
    return rx.cond(
        row.kind == "folder",
        folder_art(row.color),
        el.span(
            kind_icon(row.kind, size),
            rx.cond(row.ext != "", el.span(row.ext, class_name="ext")),
            rx.cond(
                row.thumb != "",
                el.img(src=row.thumb, alt="", loading="lazy", class_name="thumb"),
            ),
            rx.cond(
                row.kind == "video", el.span(rx.icon("play", size=14), class_name="play")
            ),
            class_name="paper",
        ),
    )


def opener(row, *children) -> rx.Component:
    return rx.cond(
        row.kind == "folder",
        rx.link(*children, href=row.href, underline="none", class_name="open"),
        el.button(*children, on_click=App.open_file(row.path), class_name="open", type="button"),
    )


def tick(row) -> rx.Component:
    return el.input(
        type="checkbox",
        checked=App.selected.contains(row.path),
        on_change=App.toggle(row.path),
        class_name="tick",
        aria_label="Select " + row.name,
    )


def item_class(base: str, row):
    return rx.cond(App.selected.contains(row.path), f"{base} picked", base)


def tile(row) -> rx.Component:
    return el.li(
        opener(
            row,
            picture(row, 34),
            el.span(row.name, class_name="tile-name", title=row.name),
            rx.cond(row.where != "", el.span(row.where, class_name="quiet tile-where")),
        ),
        tick(row),
        class_name=item_class("tile", row),
        key=row.path,
    )


def line(row) -> rx.Component:
    return el.li(
        tick(row),
        opener(
            row,
            el.span(picture(row, 18), class_name="line-picture"),
            el.span(
                el.span(row.name, class_name="line-name"),
                rx.cond(row.where != "", el.span(row.where, class_name="quiet")),
                class_name="line-text",
            ),
            el.span(row.when, class_name="line-when quiet"),
            el.span(row.size, class_name="line-size quiet"),
        ),
        class_name=item_class("line", row),
        key=row.path,
    )


def tools() -> rx.Component:
    return el.div(
        el.span(App.count_text, class_name="quiet count"),
        el.select(
            el.option("Name", value="name"),
            el.option("Newest first", value="newest"),
            el.option("Oldest first", value="oldest"),
            el.option("Largest first", value="largest"),
            value=App.sort,
            on_change=App.set_sort,
            class_name="input sort",
            aria_label="Sort by",
        ),
        rx.cond(
            App.view == "list",
            button(
                rx.icon("layout-grid", size=18),
                kind="icon",
                on_click=App.set_view("grid"),
                aria_label="Show as pictures",
                title="Show as pictures",
            ),
            button(
                rx.icon("list", size=18),
                kind="icon",
                on_click=App.set_view("list"),
                aria_label="Show as a list",
                title="Show as a list",
            ),
        ),
        class_name="tools",
    )


def picked_bar() -> rx.Component:
    return el.div(
        button(
            rx.icon("x", size=20), kind="icon", on_click=App.clear_selection, aria_label="Clear selection"
        ),
        el.span(App.picked.to_string() + " selected", class_name="picked-count"),
        button(
            rx.cond(App.all_picked, "Select none", "Select all"),
            on_click=App.toggle_all,
            kind="quiet",
            custom_attrs={"data-wide": ""},
        ),
        rx.cond(
            App.picked_download != "",
            el.a(
                rx.icon("download", size=20),
                el.span("Download"),
                href=App.picked_download,
                class_name="btn btn-quiet",
                download=True,
            ),
            button(
                rx.icon("download", size=20), el.span("Download"), kind="quiet", on_click=App.too_many
            ),
        ),
        rx.cond(
            App.can_change_picked,
            rx.fragment(
                rx.cond(
                    App.picked == 1,
                    button(
                        rx.icon("pencil", size=20), el.span("Rename"), kind="quiet", on_click=App.ask_rename
                    ),
                ),
                button(
                    rx.icon("folder-input", size=20), el.span("Move"), kind="quiet", on_click=App.ask_move
                ),
                button(
                    rx.icon("trash-2", size=20), el.span("Delete"), kind="quiet", on_click=App.ask_delete
                ),
            ),
        ),
        class_name="picked-bar",
        role="toolbar",
        aria_label="Selected items",
    )


def heading() -> rx.Component:
    return el.div(
        rx.cond(
            App.path != "",
            el.nav(
                rx.link("Home", href="/", underline="none"),
                rx.foreach(
                    App.crumbs,
                    lambda c: rx.fragment(
                        el.span("/", class_name="slash"), rx.link(c.name, href=c.href, underline="none")
                    ),
                ),
                class_name="crumbs",
                aria_label="Location",
            ),
        ),
        el.div(
            el.h1(App.heading),
            rx.cond(
                App.is_admin & (App.path != "") & (App.crumbs.length() == 0),
                rx.dropdown_menu.root(
                    rx.dropdown_menu.trigger(
                        el.button(
                            rx.icon("ellipsis", size=20),
                            class_name="btn btn-icon",
                            type="button",
                            aria_label="Folder options",
                        )
                    ),
                    rx.dropdown_menu.content(
                        rx.dropdown_menu.item("Who can use this", on_click=App.ask_folder_access),
                        rx.dropdown_menu.item("Rename", on_click=App.ask_rename_place),
                        rx.dropdown_menu.item("Delete", on_click=App.ask_delete_place),
                        class_name="menu",
                    ),
                ),
            ),
            class_name="title-row",
        ),
        class_name="heading",
    )


def nothing_here() -> rx.Component:
    return rx.cond(
        App.query != "",
        el.div(
            el.h2("No matches"),
            el.p("Search looks at file and folder names. Try fewer letters."),
            class_name="empty",
        ),
        rx.cond(
            App.can_read,
            el.div(
                el.h2("This folder is empty"),
                rx.cond(
                    App.can_write,
                    rx.fragment(
                        el.p("Add files from your device. On a computer you can also drop them here."),
                        button("Upload files", kind="main", custom_attrs={"data-pick": "files"}),
                    ),
                    el.p("You can view this folder but not add to it."),
                ),
                class_name="empty",
            ),
            el.div(
                el.h2("You can add files here"),
                el.p("What's already inside is private. Anything you add goes straight in."),
                button("Upload files", kind="main", custom_attrs={"data-pick": "files"}),
                class_name="empty",
            ),
        ),
    )


def listing() -> rx.Component:
    return rx.fragment(
        rx.cond(
            App.rows.length() > 0,
            rx.fragment(
                rx.cond(App.picked > 0, picked_bar(), tools()),
                rx.cond(
                    App.view == "list",
                    el.ul(rx.foreach(App.rows, line), class_name="lines"),
                    el.ul(rx.foreach(App.rows, tile), class_name="tiles"),
                ),
                rx.cond(
                    App.has_more,
                    el.div(button("Show more", on_click=App.show_more), class_name="more"),
                ),
            ),
            nothing_here(),
        )
    )


def viewer() -> rx.Component:
    p = App.preview
    cannot = el.div(
        el.p("This browser can't show this kind of file."),
        el.a("Download it", href=p.download, class_name="btn btn-main", download=True),
        class_name="cannot",
    )
    return rx.dialog.root(
        rx.dialog.content(
            el.div(
                rx.dialog.title(p.name, class_name="viewer-name"),
                el.a(
                    rx.icon("external-link", size=20),
                    href=p.src,
                    target="_blank",
                    class_name="btn btn-dark",
                    aria_label="Open in a new tab",
                    title="Open in a new tab",
                ),
                el.a(
                    rx.icon("download", size=20),
                    href=p.download,
                    class_name="btn btn-dark",
                    download=True,
                    aria_label="Download",
                    title="Download",
                ),
                el.button(
                    rx.icon("x", size=22),
                    on_click=App.close_preview(False),
                    class_name="btn btn-dark",
                    type="button",
                    aria_label="Close",
                    title="Close",
                ),
                class_name="viewer-top",
            ),
            el.div(
                rx.match(
                    p.mode,
                    ("image", el.img(src=p.src, alt=p.name, key=p.path, class_name="media")),
                    (
                        "video",
                        el.video(
                            src=p.src,
                            key=p.path,
                            controls=True,
                            auto_play=True,
                            plays_inline=True,
                            class_name="media",
                        ),
                    ),
                    ("audio", el.audio(src=p.src, key=p.path, controls=True, class_name="media")),
                    ("frame", el.iframe(src=p.src, title=p.name, key=p.path, class_name="media frame")),
                    rx.fragment(),
                ),
                rx.cond(
                    p.mode == "none",
                    el.div(cannot, class_name="always"),
                    el.div(cannot, class_name="if-failed"),
                ),
                class_name="viewer-stage",
            ),
            el.button(
                rx.icon("chevron-left", size=28),
                on_click=App.step_preview(-1),
                class_name="step step-back",
                type="button",
                aria_label="Previous",
                custom_attrs={"data-step": "back"},
            ),
            el.button(
                rx.icon("chevron-right", size=28),
                on_click=App.step_preview(1),
                class_name="step step-on",
                type="button",
                aria_label="Next",
                custom_attrs={"data-step": "on"},
            ),
            class_name="viewer",
            aria_describedby=rx.Var("undefined"),
        ),
        open=p.path != "",
        on_open_change=App.close_preview,
    )


def move_dialog() -> rx.Component:
    return dialog(
        "move",
        "Move to",
        el.div(
            rx.cond(
                App.move_path != "",
                button(
                    rx.icon("arrow-left", size=18), kind="icon", on_click=App.move_up, aria_label="Back"
                ),
            ),
            el.span(rx.cond(App.move_path != "", App.move_crumbs.join(" / "), "Home")),
            class_name="move-where",
        ),
        el.div(
            rx.foreach(
                App.move_choices,
                lambda name: el.button(
                    rx.icon("folder", size=18),
                    el.span(name),
                    rx.icon("chevron-right", size=16),
                    on_click=App.move_into(name),
                    class_name="move-choice",
                    type="button",
                ),
            ),
            rx.cond(
                App.move_choices.length() == 0,
                el.p("No folders inside this one.", class_name="quiet move-none"),
            ),
            class_name="move-list",
        ),
        dialog_buttons(
            button("Move here", kind="main", on_click=App.move_here, disabled=App.move_path == "")
        ),
    )


def files_page() -> rx.Component:
    return shell(
        heading(),
        rx.cond((App.path == "") & (App.query == ""), home(), listing()),
        # Read by assets/app.js to know where uploads go and whether they're allowed.
        el.div(
            id="drop-target",
            hidden=True,
            custom_attrs={"data-path": App.path, "data-write": App.can_write & (App.path != "")},
        ),
        el.button(id="refresh", hidden=True, on_click=App.refresh, type="button", tab_index=-1),
        dialogs=(
            dialog(
                "new_folder",
                App.dialog_title,
                el.form(
                    text_field("Name", "name", auto_focus=True, auto_complete="off", max_length=200),
                    dialog_buttons(button("Make folder", kind="main", type="submit")),
                    on_submit=App.make_folder,
                ),
            ),
            dialog(
                "rename",
                "Rename",
                el.form(
                    text_field(
                        "Name",
                        "name",
                        default_value=App.draft,
                        auto_focus=True,
                        auto_complete="off",
                        max_length=200,
                    ),
                    dialog_buttons(button("Rename", kind="main", type="submit")),
                    on_submit=App.rename,
                ),
            ),
            dialog(
                "delete",
                "Delete " + App.dialog_title + "?",
                el.p(f"It goes to the trash and can be restored for {config.TRASH_DAYS} days."),
                dialog_buttons(button("Delete", kind="danger", on_click=App.delete)),
            ),
            move_dialog(),
            access_dialog(),
            viewer(),
        ),
    )
