"""Lets in devices on the home network and turns everyone else away.

Three checks on every request, including the live connection the pages use:
  1. The device's address has to be a home-network address.
  2. The address typed in the browser has to be a home address too. If a router is ever
     set to forward traffic here from the internet, this still says no.
  3. Requests that change something have to come from this app's own pages.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from .core import config

_LOCAL_ENDINGS = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localdomain")

_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"same-origin"),
]
_PAGE_POLICY = (
    b"content-security-policy",
    b"object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
)


def is_home_address(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip.version == net.version and ip in net for net in config.HOME_NETWORKS)


def is_home_host(host_header: str) -> bool:
    try:
        host = (urlsplit(f"//{host_header}").hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if not host:
        return False
    if is_home_address(host) or host in config.EXTRA_HOSTNAMES:
        return True
    if host.replace(".", "").isdigit() or ":" in host:
        return False
    return "." not in host or host.endswith(_LOCAL_ENDINGS)


class HomeOnly:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = {}
        for key, value in scope["headers"]:
            headers.setdefault(key.lower(), value.decode("latin-1"))
        client = (scope.get("client") or ("", 0))[0]
        host = headers.get(b"host", "")

        allowed = is_home_address(client) and is_home_host(host)
        if allowed and (scope["type"] == "websocket" or scope["method"] not in ("GET", "HEAD")):
            origin = headers.get(b"origin")
            allowed = origin is None or urlsplit(origin).netloc.lower() == host.lower()

        if not allowed:
            await self._refuse(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in [*_HEADERS, _PAGE_POLICY] if h[0] not in present]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)

    async def _refuse(self, scope, receive, send) -> None:
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")],
            }
        )
        await send({"type": "http.response.body", "body": b"Only available on the home network."})
