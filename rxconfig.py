import reflex as rx

from drive.core import config

config = rx.Config(
    app_name="drive",
    frontend_port=config.PORT,
    backend_port=config.PORT,
    backend_host=config.HOST,
    telemetry_enabled=False,
    show_built_with_reflex=False,
    # Page state holds file names, so keep it in memory rather than in files on disk.
    state_manager_mode="memory",
    redis_token_expiration=12 * 3600,
    plugins=[
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(accent_color="gray", radius="medium", has_background=False)
        )
    ],
    disable_plugins=[rx.plugins.SitemapPlugin],
)
