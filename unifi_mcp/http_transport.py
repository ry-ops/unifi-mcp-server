# unifi_mcp/http_transport.py: serve MCP over Streamable HTTP, for clients on other machines (3.10.0).
#
# Off by default (stdio). UNIFI_MCP_TRANSPORT=http turns it on, and then:
# - UNIFI_MCP_AUTH_TOKEN is required, 32+ characters: every request needs `Authorization: Bearer <token>`,
#   compared in constant time. With no token the server refuses to start: an open endpoint could run every tool.
# - It listens on 127.0.0.1:8765 unless UNIFI_MCP_HOST / UNIFI_MCP_PORT say otherwise. The connection is plain
#   HTTP: to reach it from another machine, put it behind TLS (a reverse proxy) or a private network such as
#   Tailscale or WireGuard, never straight on the internet.
# - Host headers are checked (DNS-rebinding protection): localhost and the listening address are always allowed;
#   UNIFI_MCP_ALLOWED_HOSTS adds more, comma-separated, e.g. unifi-mcp.tailnet.ts.net:*

import hmac
import os
from typing import Any, Callable, Dict

import unifi_mcp.client as uc

DEFAULT_PORT = 8765
MIN_TOKEN = 32
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def settings() -> Dict[str, Any]:
    """The HTTP settings from the environment; raises UniFiConfigError when they aren't safe to run."""
    token = os.getenv("UNIFI_MCP_AUTH_TOKEN", "").strip()
    if len(token) < MIN_TOKEN or not token.isprintable():
        raise uc.UniFiConfigError(
            f"UNIFI_MCP_TRANSPORT=http needs UNIFI_MCP_AUTH_TOKEN, at least {MIN_TOKEN} printable characters "
            "(e.g. openssl rand -hex 32). Without one, anyone who can reach the port could run every tool.")
    host = os.getenv("UNIFI_MCP_HOST", "").strip() or "127.0.0.1"
    port = uc.env_int("UNIFI_MCP_PORT", DEFAULT_PORT, 1, 65535)
    allowed = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    if host not in LOOPBACK | {"0.0.0.0", "::"}:
        allowed.append(f"{host}:*")
    allowed += [h.strip() for h in os.getenv("UNIFI_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    return {"token": token, "host": host, "port": port, "allowed_hosts": allowed}


class BearerAuth:
    """ASGI middleware: every HTTP request needs the bearer token, or gets 401."""

    def __init__(self, app: Callable, token: str):
        self.app, self.token = app, token.encode()

    async def __call__(self, scope: Dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            given = headers.get(b"authorization", b"")
            scheme, _, value = given.partition(b" ")
            if scheme.lower() != b"bearer" or not hmac.compare_digest(value.strip(), self.token):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)


def run(mcp: Any) -> None:
    """Serve the FastMCP server over Streamable HTTP at /mcp, behind the bearer token."""
    import uvicorn
    from mcp.server.transport_security import TransportSecuritySettings

    s = settings()
    mcp.settings.host, mcp.settings.port = s["host"], s["port"]
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=s["allowed_hosts"], allowed_origins=[])
    if s["host"] not in LOOPBACK:
        uc.log(f"Listening on {s['host']}:{s['port']} without TLS: reach it over a private network or a TLS proxy.")
    uc.log(f"MCP over HTTP at http://{s['host']}:{s['port']}/mcp (Authorization: Bearer <UNIFI_MCP_AUTH_TOKEN>)")
    uvicorn.run(BearerAuth(mcp.streamable_http_app(), s["token"]), host=s["host"], port=s["port"], log_level="warning")


def transport() -> str:
    value = os.getenv("UNIFI_MCP_TRANSPORT", "").strip().lower() or "stdio"
    if value not in ("stdio", "http"):
        raise uc.UniFiConfigError(f"UNIFI_MCP_TRANSPORT must be stdio or http, got {value!r}")
    return value

