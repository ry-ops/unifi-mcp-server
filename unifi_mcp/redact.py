# unifi_mcp/redact.py
# Keeps secrets out of what the AI sees. Every registered tool is wrapped:
# - results: string values of secret fields (SECRET_FIELDS from the specs, plus a name pattern as a backstop for
#   responses the specs don't describe) are replaced with PLACEHOLDER;
# - errors: the same fields are hidden in error text, which can echo a request or response body;
# - writes: update_* tools replace the whole object, so an AI that reads a redacted object and writes it back would
#   send PLACEHOLDER as the new password. Before such a PUT/PATCH, every PLACEHOLDER in the body is replaced with
#   the object's current value. A create can't have a current value, so a PLACEHOLDER there is refused.
# UNIFI_SHOW_SECRETS=true turns all of this off.

import copy, functools, inspect, re
from typing import Any, Callable, Dict, List, Optional

from unifi_mcp import client as uc
from unifi_mcp.tools import FUNCTIONS, OPERATIONS, SECRET_FIELDS

PLACEHOLDER = "[REDACTED]"
_BACKSTOP = re.compile(r"pass(word|phrase)|secret|psk$|pre_?shared_?key$|private_?key", re.I)
_FIELDS = set(SECRET_FIELDS)
_IN_TEXT = re.compile(r'("(?:%s)"\s*:\s*)"(?:[^"\\]|\\.)*"' % "|".join(map(re.escape, sorted(_FIELDS | {"secret"}))), re.I)

class UniFiSecretError(uc.UniFiHTTPError):
    pass

def is_secret(key: str) -> bool:
    return key in _FIELDS or bool(_BACKSTOP.search(key))

def redact(value: Any) -> Any:
    """A copy of value with every secret string replaced by PLACEHOLDER."""
    if isinstance(value, dict):
        return {k: (PLACEHOLDER if is_secret(k) and isinstance(v, str) and v else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value

def redact_text(text: str) -> str:
    return _IN_TEXT.sub(lambda m: m.group(1) + '"' + PLACEHOLDER + '"', text)

def has_placeholder(value: Any) -> bool:
    if isinstance(value, dict):
        return any(has_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return any(has_placeholder(v) for v in value)
    return value == PLACEHOLDER

def _same_except_secrets(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        keys = {k for k in a.keys() | b.keys() if not is_secret(k)}
        return all(_same_except_secrets(a.get(k), b.get(k)) for k in keys)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_except_secrets(x, y) for x, y in zip(a, b))
    return a == b

def restore(body: Any, current: Any, path: str = "body") -> Any:
    """body with each PLACEHOLDER replaced by the value at the same place in current.
    List items are matched by their other fields (a pre-shared key by its network), not by position."""
    if body == PLACEHOLDER:
        if not isinstance(current, str) or not current:
            raise UniFiSecretError(f"{path} is {PLACEHOLDER} but the current object has no value there to keep. "
                                   "Send the real value, or leave the field out.")
        return current
    if isinstance(body, dict):
        cur = current if isinstance(current, dict) else {}
        return {k: restore(v, cur.get(k), f"{path}.{k}") for k, v in body.items()}
    if isinstance(body, list):
        cur = current if isinstance(current, list) else []
        out = []
        for i, item in enumerate(body):
            if not has_placeholder(item):
                out.append(item)
                continue
            match = [c for c in cur if _same_except_secrets(item, c)]
            if len(match) != 1:
                raise UniFiSecretError(f"{path}[{i}] has {PLACEHOLDER} and matches {len(match)} current entries, so its "
                                       "value can't be kept. Send the real value for this entry.")
            out.append(restore(item, match[0], f"{path}[{i}]"))
        return out
    return body

def _reader(op: Dict[str, Any]) -> Optional[Callable[..., Any]]:
    """The GET tool for the same path as a PUT/PATCH (update_wifi_broadcast -> get_wifi_broadcast_details)."""
    get = next((o for o in OPERATIONS if o["method"] == "GET" and o["path"] == op["path"] and o["api"] == op["api"]), None)
    return FUNCTIONS[get["name"]] if get else None

def wrap(fn: Callable[..., Any], op: Optional[Dict[str, Any]] = None) -> Callable[..., Any]:
    """fn with secrets hidden in its results and errors, and kept on write. Same signature and docstring."""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if uc.SHOW_SECRETS:
            return fn(*args, **kwargs)
        body = kwargs.get("body")
        if op and op.get("body_has_secrets") and has_placeholder(body):
            reader = _reader(op) if op["method"] in ("PUT", "PATCH") else None
            if reader is None:
                raise UniFiSecretError(f"{op['name']} can't take {PLACEHOLDER}: there's no current value to keep. "
                                       "Send the real value.")
            wanted = set(inspect.signature(reader).parameters)
            current = reader(**{k: v for k, v in kwargs.items() if k in wanted})
            kwargs["body"] = restore(copy.deepcopy(body), current)
        try:
            return redact(fn(*args, **kwargs))
        except uc.UniFiHTTPError as e:
            clean = type(e)(redact_text(str(e)))
            clean.__dict__.update({k: redact_text(v) if isinstance(v, str) else v for k, v in vars(e).items()})
            raise clean from None
    return wrapper
