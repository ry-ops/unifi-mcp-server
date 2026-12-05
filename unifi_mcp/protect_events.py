# unifi_mcp/protect_events.py
# collect_protect_events: Protect's live feeds are WebSocket subscriptions (/v1/subscribe/events, devices, updates).
# An MCP tool call returns once, so this listens for a few seconds and returns what arrived. The Protect API keeps
# no event history: anything older than the listening window isn't available through it.

import json, time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from websockets.exceptions import InvalidStatus, WebSocketException
from websockets.sync.client import connect

from unifi_mcp import client as uc

FEEDS = ("events", "devices", "updates")
MODEL_KEYS = ("nvr", "camera", "chime", "light", "viewer", "speaker", "bridge", "sensor", "siren", "fob", "relay",
              "aiProcessor", "aiPort", "linkStation", "event", "externalArmProfile")
MAX_SECONDS, MAX_MESSAGES = 60, 200


def collect(seconds: int = 10, feed: str = "events", model_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    if feed not in FEEDS:
        raise uc.UniFiHTTPError(f"feed must be one of {', '.join(FEEDS)}")
    seconds = max(1, min(int(seconds), MAX_SECONDS))
    path = f"/v1/subscribe/{feed}"
    if feed == "updates":
        keys = list(model_keys or [])
        bad = [k for k in keys if k not in MODEL_KEYS]
        if not keys or bad:
            raise uc.UniFiHTTPError(f"feed=updates needs model_keys from: {', '.join(MODEL_KEYS)}"
                                    + (f" (not {', '.join(bad)})" if bad else ""))
        path += "?modelKeys=" + quote(",".join(keys))
    if not uc.UNIFI_API_KEY:
        raise uc.UniFiHTTPError("UNIFI_API_KEY is not set. Create one at unifi.ui.com and put it in secrets.env.")
    if not uc.app_present("protect"):
        raise uc.UniFiHTTPError(f"{uc.APP_NAME['protect']} isn't running on this console, or the cloud connector can't reach it "
                                "(GET /v1/meta/info answers 404).")
    url = "wss://" + uc.app_base("protect").removeprefix("https://") + path
    messages: List[Any] = []
    deadline = time.monotonic() + seconds
    try:
        with connect(url, additional_headers={"X-API-KEY": uc.UNIFI_API_KEY},
                     open_timeout=uc.REQUEST_TIMEOUT_S, max_size=2 ** 22) as ws:
            while len(messages) < MAX_MESSAGES:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    raw = ws.recv(timeout=left)
                except TimeoutError:
                    break
                try:
                    messages.append(json.loads(raw))
                except ValueError:
                    messages.append({"raw": str(raw)[:500]})
    except InvalidStatus as e:
        status = e.response.status_code
        raise uc.UniFiHTTPError(f"GET {path} (WebSocket) -> {status}; the console or cloud connector refused the "
                                "subscription.") from None
    except (WebSocketException, OSError) as e:
        raise uc.UniFiHTTPError(f"Protect {feed} feed failed: {e}") from None
    out: Dict[str, Any] = {"feed": feed, "seconds": seconds, "count": len(messages), "messages": messages}
    if len(messages) >= MAX_MESSAGES:
        out["note"] = f"Stopped at {MAX_MESSAGES} messages; listen for less time."
    elif not messages:
        out["note"] = "Nothing happened while listening. The API keeps no history; check the UniFi Protect app for older events."
    return out
