"""Sign-in and first-time setup. Plain forms, so password managers work."""

from __future__ import annotations

import reflex as rx

from ..core import config
from ..state import App
from .parts import accent_style, button, logo, note, plain_form, text_field

el = rx.el


def _frame(*children) -> rx.Component:
    return rx.fragment(
        accent_style(),
        rx.cond(
            App.ready,
            el.main(
                el.div(logo("big"), class_name="entry-logo"),
                el.div(*children, class_name="entry-card"),
                class_name="entry",
            ),
            el.div(class_name="loading", aria_label="Loading"),
        ),
    )


def login_page() -> rx.Component:
    return _frame(
        el.h1("Sign in"),
        note(),
        plain_form(
            text_field("Name", "name", auto_complete="username", required=True, auto_focus=True),
            text_field(
                "Password", "password", type="password", auto_complete="current-password", required=True
            ),
            button("Sign in", kind="main", type="submit"),
            action="/api/login",
        ),
        el.p("Forgot your password? An admin can set a new one.", class_name="quiet"),
    )


def setup_page() -> rx.Component:
    return _frame(
        el.h1("Set up your drive"),
        el.p("You'll be the first admin. You can add everyone else afterward.", class_name="quiet"),
        note(),
        plain_form(
            rx.cond(
                App.needs_code,
                text_field(
                    "Setup code",
                    "code",
                    "Six digits, shown in the window running the app.",
                    input_mode="numeric",
                    auto_complete="off",
                    required=True,
                ),
            ),
            text_field("Your name", "name", auto_complete="username", required=True, max_length=40),
            text_field(
                "Password",
                "password",
                f"At least {config.MIN_PASSWORD} characters.",
                type="password",
                auto_complete="new-password",
                required=True,
                min_length=config.MIN_PASSWORD,
            ),
            text_field(
                "Password again", "again", type="password", auto_complete="new-password", required=True
            ),
            el.label(
                el.input(type="checkbox", name="starter", value="1", default_checked=True),
                el.span("Start with Pictures, Videos and Documents folders"),
                class_name="choice",
            ),
            button("Create admin account", kind="main", type="submit"),
            action="/api/setup",
        ),
    )
