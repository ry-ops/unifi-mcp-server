# unifi_mcp/client.py
# HTTP client for the UniFi APIs: api.ui.com by default, the console itself in local mode, a made-up network in demo mode.
# - Every request goes to https://api.ui.com with one X-API-KEY
# - Site Manager calls hit api.ui.com directly
# - Network calls go through the Site Manager cloud connector:
#   /v1/connector/consoles/{consoleId}/proxy/network/integration/v1/...
# - Console and default site are auto-discovered unless pinned in the environment

from typing import Any, Dict, List, Optional
from pathlib import Path
from urllib.parse import quote
import os, sys, re, shlex, subprocess, time, requests

from unifi_mcp import paths

# ========= Load Environment Variables from secrets.env =========
def log(msg: str) -> None:
    # stdout is the MCP stdio channel, so all logging goes to stderr
    print(msg, file=sys.stderr)

BLANK_MEANS_UNSET = ("UNIFI_API_KEY", "UNIFI_API_KEY_COMMAND")

def clear_blank_settings() -> None:
    """Treat an unexpanded ${...} placeholder in any UNIFI_* variable as unset, and an empty API key or key command
    too: the Claude Code plugin passes "" for a key left blank, and that mustn't hide secrets.env or the Keychain.
    Other empty settings stay as they are, so an empty UNIFI_READ_ONLY still keeps secrets.env from turning writes on."""
    for key in [k for k in os.environ if k.startswith("UNIFI_")]:
        value = os.environ[key].strip()
        if (value.startswith("${") and value.endswith("}")) or (not value and key in BLANK_MEANS_UNSET):
            del os.environ[key]

def load_env_file(env_file: Optional[Path] = None) -> None:
    """Load KEY=VALUE lines from secrets.env (see unifi_mcp/paths.py for where). Real env vars win."""
    env_file = env_file or paths.env_file()
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)

clear_blank_settings()
load_env_file()

KEYCHAIN_SERVICE = "unifi-mcp-server"

def keychain_key() -> str:
    """The API key from the macOS Keychain, when secrets.env and the environment don't set one. Add it with
    security add-generic-password -s unifi-mcp-server -a UNIFI_API_KEY -w
    (it asks for the key, so it stays out of shell history)."""
    if sys.platform != "darwin" or os.getenv("UNIFI_KEYCHAIN", "").strip().lower() in ("0", "false", "no", "off"):
        return ""
    try:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "UNIFI_API_KEY", "-w"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""

class UniFiHTTPError(RuntimeError):
    pass

class UniFiConfigError(RuntimeError):
    pass

def env_bool(name: str, default: bool) -> bool:
    """true/false (also 1/0, yes/no, on/off). Anything else stops startup rather than guessing."""
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise UniFiConfigError(f"{name} must be true or false, got {raw!r}")

def env_int(name: str, default: int, low: int, high: int) -> int:
    """A whole-number setting, checked at startup so a typo fails with a clear message."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise UniFiConfigError(f"{name} must be a whole number between {low} and {high}, got {raw!r}") from None
    if not low <= value <= high:
        raise UniFiConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value

def command_key() -> str:
    """The API key printed by UNIFI_API_KEY_COMMAND, e.g. a password manager's CLI:
    UNIFI_API_KEY_COMMAND=op read op://Homelab/unifi-mcp/credential
    Run once at startup, without a shell (wrap it in sh -c for pipes); the first line of its output is the key.
    So each machine keeps only the command, and the key lives in one place."""
    command = os.getenv("UNIFI_API_KEY_COMMAND", "").strip()
    if not command:
        return ""
    timeout = env_int("UNIFI_API_KEY_COMMAND_TIMEOUT_S", 60, 1, 600)  # long enough to approve a Touch ID or unlock prompt
    try:
        r = subprocess.run(shlex.split(command), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise UniFiConfigError(f"UNIFI_API_KEY_COMMAND didn't finish in {timeout} s (UNIFI_API_KEY_COMMAND_TIMEOUT_S); "
                               "is the password manager locked or waiting for approval?")
    except (OSError, ValueError) as e:
        raise UniFiConfigError(f"UNIFI_API_KEY_COMMAND couldn't run: {e}")
    if r.returncode != 0:
        raise UniFiConfigError(f"UNIFI_API_KEY_COMMAND exited with {r.returncode}: {(r.stderr or '').strip()[:200]}")
    key = next((line.strip() for line in r.stdout.splitlines() if line.strip()), "")
    if not key:
        raise UniFiConfigError("UNIFI_API_KEY_COMMAND printed nothing; it should print the API key")
    return key

# ========= Configuration =========
CLOUD_BASE        = "https://api.ui.com"
# A made-up home network answers every call (unifi_mcp/demo.py): no key, no traffic, always read-only (3.11.0)
DEMO              = env_bool("UNIFI_DEMO", False)
# The key, first found wins: UNIFI_API_KEY (environment, then secrets.env), UNIFI_API_KEY_COMMAND, the macOS Keychain
_ENV_KEY          = "" if DEMO else os.getenv("UNIFI_API_KEY", "").strip()
_CMD_KEY          = "" if DEMO or _ENV_KEY else command_key()
UNIFI_API_KEY     = "" if DEMO else _ENV_KEY or _CMD_KEY or keychain_key()
# Where the key came from, so a 401 can say which one to replace (never the key itself)
KEY_SOURCE        = ("demo (UNIFI_DEMO=true; no key used)" if DEMO else
                     "UNIFI_API_KEY (environment or secrets.env)" if _ENV_KEY else "UNIFI_API_KEY_COMMAND" if _CMD_KEY
                     else "macOS Keychain" if UNIFI_API_KEY else "none")
# Local mode (3.11.0): talk to the console on the LAN instead of through api.ui.com, at the "Local Console" server
# the specs list (https://{consoleIP}/proxy/network/integration). Needs a key made on the console itself. Site
# Manager and Mobility tools are cloud-only, so they aren't loaded.
def env_local_url(name: str = "UNIFI_LOCAL_URL") -> str:
    raw = os.getenv(name, "").strip().rstrip("/")
    if not raw:
        return ""
    if not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:\d{1,5})?|https://\[[0-9A-Fa-f:]+\](:\d{1,5})?", raw):
        raise UniFiConfigError(f"{name} must be https:// and the console's address only, e.g. https://192.168.1.1, got {raw!r}")
    return raw
LOCAL_URL         = "" if DEMO else env_local_url()
LOCAL             = bool(LOCAL_URL)
# The console's certificate is usually self-signed. Pin it (safest), trust a CA file, or, knowingly, don't check.
def env_fingerprint(name: str = "UNIFI_LOCAL_CERT_SHA256") -> str:
    raw = os.getenv(name, "").strip().replace(":", "").lower()
    if raw and not re.fullmatch(r"[0-9a-f]{64}", raw):
        raise UniFiConfigError(f"{name} must be the certificate's SHA-256 fingerprint (64 hex digits, colons allowed)")
    return raw
LOCAL_CERT_SHA256 = env_fingerprint() if LOCAL else ""
LOCAL_CA_BUNDLE   = os.getenv("UNIFI_LOCAL_CA_BUNDLE", "").strip() if LOCAL else ""
if LOCAL_CA_BUNDLE and not Path(LOCAL_CA_BUNDLE).is_file():
    raise UniFiConfigError(f"UNIFI_LOCAL_CA_BUNDLE: no file at {LOCAL_CA_BUNDLE}")

# The demo has its own console and site, so pinned ones from a real setup are ignored
UNIFI_CONSOLE_ID  = "" if DEMO else os.getenv("UNIFI_CONSOLE_ID", "").strip()
UNIFI_SITE_ID     = "" if DEMO else os.getenv("UNIFI_SITE_ID", "").strip()
# Read-only unless the user turns writes on (3.0.0): a missing setting must never mean "may change the network"
READ_ONLY         = env_bool("UNIFI_READ_ONLY", True) or DEMO
REQUEST_TIMEOUT_S = env_int("UNIFI_TIMEOUT_S", 30, 1, 600)
# Tool results hide Wi-Fi passphrases and guest passwords unless this is true (3.0.1)
SHOW_SECRETS      = env_bool("UNIFI_SHOW_SECRETS", False)
# all_pages stops after this many items, so one call can't flood the AI's context
MAX_ITEMS         = env_int("UNIFI_MAX_ITEMS", 1000, 1, 100_000)

# Extra UniFi applications to load tools for, beyond Network and Site Manager (3.6.0). Comma-separated.
OPTIONAL_APIS     = ("protect", "innerspace", "mobility")
def env_apis(name: str = "UNIFI_APIS") -> frozenset:
    wanted = {a.strip().lower() for a in os.getenv(name, "").split(",") if a.strip()}
    unknown = wanted - set(OPTIONAL_APIS)
    if unknown:
        raise UniFiConfigError(f"{name}: unknown {', '.join(sorted(unknown))}; choose from {', '.join(OPTIONAL_APIS)}")
    return frozenset(wanted)
# How many tools to load (3.10.0): lean (the essentials, for small context), mean (all Network and Site Manager
# tools, the default) or angry (mean plus every optional API). Writes stay off unless UNIFI_READ_ONLY=false.
PROFILES          = ("lean", "mean", "angry")
def env_profile(name: str = "UNIFI_PROFILE") -> str:
    value = os.getenv(name, "").strip().lower() or "mean"  # aNgRy works too
    if value not in PROFILES:
        raise UniFiConfigError(f"{name} must be one of {', '.join(PROFILES)}, got {value!r}")
    return value
PROFILE           = env_profile()
APIS              = frozenset(OPTIONAL_APIS) if PROFILE == "angry" else env_apis()
CLOUD_ONLY_APIS   = frozenset({"cloud", "mobility"})  # Site Manager and Mobility live at api.ui.com, not on the console
if LOCAL:
    APIS -= CLOUD_ONLY_APIS
MODE              = "demo" if DEMO else "local" if LOCAL else "cloud"
# Permanently disabling a camera microphone can't be undone, so that tool needs its own opt-in
ALLOW_MIC_DISABLE = env_bool("UNIFI_PROTECT_ALLOW_MIC_DISABLE", False)

NETWORK_PREFIX = "/proxy/network/integration"
APP_PREFIX     = {"network": NETWORK_PREFIX, "protect": "/proxy/protect/integration", "innerspace": "/proxy/innerspace/integration"}
APP_INFO       = {"protect": "/v1/meta/info", "innerspace": "/v1/floor_plans"}  # a cheap call that shows the app is there
APP_NAME       = {"protect": "UniFi Protect", "innerspace": "UniFi InnerSpace", "mobility": "UniFi Mobility"}

# Retries: 429 for any method (the request wasn't processed); 502/503/504 and connection errors for GET only,
# since a write may have reached the console before the gateway gave up.
RETRY_STATUSES   = {429, 502, 503, 504}
RETRY_ATTEMPTS   = 3        # retries after the first try
RETRY_BACKOFF_S  = 1.0      # 1 s, 2 s, 4 s
RETRY_AFTER_MAX_S = 30.0    # longest Retry-After we'll wait for
_sleep = time.sleep         # replaced in tests

# ========= HTTP =========
SESSION = requests.Session()

class ConsoleAdapter(requests.adapters.HTTPAdapter):
    """HTTPS to the console in local mode. With a fingerprint it accepts exactly that certificate, whoever signed it
    (a console's self-signed one): urllib3 compares it during the handshake and drops the connection, before anything
    is sent, if it doesn't match. With a CA bundle it trusts that CA. Requests never pass verify themselves, and
    there is no way to turn checking off."""
    def __init__(self, fingerprint: str = "", ca_bundle: str = "") -> None:
        self.fingerprint, self.ca_bundle = fingerprint, ca_bundle
        super().__init__()

    def _trust(self, verify: Any) -> Any:
        return self.ca_bundle or verify

    def build_connection_pool_key_attributes(self, request: Any, verify: Any, cert: Any = None) -> tuple:
        host, pool = super().build_connection_pool_key_attributes(request, self._trust(verify), cert)
        if self.fingerprint:
            pool.pop("ca_certs", None)
            pool.pop("ca_cert_dir", None)
            pool["cert_reqs"] = "CERT_NONE"
            pool["assert_fingerprint"] = self.fingerprint
        return host, pool

    def cert_verify(self, conn: Any, url: str, verify: Any, cert: Any) -> None:
        # requests sets CA checking on each connection again before sending; put the pin back in its place
        super().cert_verify(conn, url, self._trust(verify), cert)
        if self.fingerprint:
            conn.cert_reqs, conn.ca_certs, conn.ca_cert_dir = "CERT_NONE", None, None
            conn.assert_fingerprint = self.fingerprint

if LOCAL and (LOCAL_CERT_SHA256 or LOCAL_CA_BUNDLE):
    SESSION.mount(LOCAL_URL + "/", ConsoleAdapter(LOCAL_CERT_SHA256, LOCAL_CA_BUNDLE))

_PLACEHOLDER = re.compile(r"\{([^}]+)\}")

def _segment(name: str, value: Any) -> str:
    """Encode one path parameter. Rejects values that could walk the proxied path."""
    if value is None or str(value) == "":
        raise UniFiHTTPError(f"Missing path parameter: {name}")
    text = str(value)
    if text in (".", "..") or "/" in text or "\\" in text:
        raise UniFiHTTPError(f"Invalid value for path parameter {name}: {text!r}")
    return quote(text, safe=":")

def build_path(template: str, path_params: Dict[str, Any]) -> str:
    return _PLACEHOLDER.sub(lambda m: _segment(m.group(1), path_params.get(m.group(1))), template)

def _retry_delay(r: Optional[requests.Response], attempt: int) -> float:
    """Retry-After (seconds) when the server sends one, else exponential backoff."""
    header = (r.headers.get("Retry-After") if r is not None and r.headers else None) or ""
    try:
        return min(max(float(header), 0.0), RETRY_AFTER_MAX_S)
    except ValueError:
        return RETRY_BACKOFF_S * (2 ** attempt)

def _explain(method: str, r: requests.Response) -> str:
    base = f"{method} {r.url} -> {r.status_code} {r.reason}; body: {(r.text or '')[:800]}"
    if r.status_code == 429:
        return ("Rate limited by api.ui.com (429) and still limited after retrying. Wait a minute, "
                "or fetch less (smaller pages, a filter). " + base)
    if r.status_code in (502, 503, 504) and "/v1/connector/" in (r.url or ""):
        return ("The cloud connector couldn't reach the console. It may be offline, rebooting, or have lost its "
                "internet link; check it with cloud_list_hosts or at unifi.ui.com. " + base)
    if r.status_code == 401 and LOCAL and (r.url or "").startswith(LOCAL_URL):
        return (f"The console rejected the API key (401), from {KEY_SOURCE}. Local mode needs a key made on the console: "
                "UniFi Network > Settings > Control Plane > Integrations. A key from unifi.ui.com doesn't work here. " + base)
    if r.status_code == 401 and (r.url or "").startswith(CLOUD_BASE):
        return (f"api.ui.com rejected the API key (401), from {KEY_SOURCE}. It is wrong, revoked or expired. "
                "Create a new one at unifi.ui.com > Settings > API Keys, with the account that owns the console, "
                "then put it in secrets.env or the Keychain and restart the server. " + base)
    if r.status_code == 403:
        url = r.url or ""
        app = "innerspace" if "/proxy/innerspace/" in url else "mobility" if "/v1/mobility/" in url else None
        if app:
            return (f"The API key can't use {APP_NAME[app]} (403). Create a key at unifi.ui.com that includes the "
                    f"{APP_NAME[app]} scope{' (write:mobility for the update tools)' if app == 'mobility' else ''}, "
                    f"or remove {app} from UNIFI_APIS. " + base)
    return base

def _demo_request(method: str, url: str, params: Dict[str, Any], binary: bool) -> Any:
    from unifi_mcp import demo
    status, result = demo.respond(method, url[len(CLOUD_BASE):], params, binary)
    if status >= 400:
        reason = {404: "Not Found", 405: "Method Not Allowed"}.get(status, "Error")
        raise UniFiHTTPError(f"{method} {url} -> {status} {reason}; body: {result} (UNIFI_DEMO=true: a made-up network)")
    return result

def _request(method: str, url: str, params: Optional[Dict[str, Any]] = None, body: Any = None,
             binary: bool = False, files: Optional[Dict[str, Any]] = None) -> Any:
    if DEMO:
        return _demo_request(method, url, {k: v for k, v in (params or {}).items() if v is not None}, binary)
    if not UNIFI_API_KEY:
        raise UniFiHTTPError("UNIFI_API_KEY is not set. Create one at unifi.ui.com and put it in secrets.env.")
    if LOCAL and not url.startswith(LOCAL_URL + "/"):
        raise UniFiHTTPError(f"Local mode: refusing request outside {LOCAL_URL}: {url}. Site Manager and Mobility "
                             "need the cloud; unset UNIFI_LOCAL_URL to use them.")
    if not LOCAL and not url.startswith(CLOUD_BASE + "/"):
        raise UniFiHTTPError(f"Refusing request outside {CLOUD_BASE}: {url}")
    params = {k: v for k, v in (params or {}).items() if v is not None}
    attempt = 0
    while True:
        try:
            r = SESSION.request(
                method,
                url,
                headers={"X-API-KEY": UNIFI_API_KEY, "Accept": "*/*" if binary else "application/json"},
                params=params,
                json=body,
                files=files,
                timeout=REQUEST_TIMEOUT_S,
            )
        except requests.exceptions.SSLError as e:
            if LOCAL:
                raise UniFiHTTPError(f"{method} {url}: the console's certificate didn't pass ({e}). Pin it with "
                                     "UNIFI_LOCAL_CERT_SHA256 (see the README for how to read the fingerprint), or set "
                                     "UNIFI_LOCAL_CA_BUNDLE.") from None
            raise UniFiHTTPError(f"{method} {url} failed TLS verification: {e}") from None
        except (requests.ConnectionError, requests.Timeout) as e:
            if method != "GET" or attempt >= RETRY_ATTEMPTS:
                where = (f"Is this machine on the console's network, and is {LOCAL_URL} its address?" if LOCAL
                         else "Check your internet connection.")
                raise UniFiHTTPError(f"{method} {url} failed: {e}. {where} "
                                     f"Or raise UNIFI_TIMEOUT_S (now {REQUEST_TIMEOUT_S}).") from None
            _sleep(_retry_delay(None, attempt))
            attempt += 1
            continue
        retryable = r.status_code == 429 or (method == "GET" and r.status_code in RETRY_STATUSES)
        if retryable and attempt < RETRY_ATTEMPTS:
            log(f"{method} {r.url} -> {r.status_code}; retrying ({attempt + 1}/{RETRY_ATTEMPTS})")
            _sleep(_retry_delay(r, attempt))
            attempt += 1
            continue
        break
    if r.status_code >= 400:
        raise UniFiHTTPError(_explain(method, r))
    if binary:
        return r.content, r.headers.get("Content-Type", "")
    if not r.text.strip():
        return {"ok": True, "status": r.status_code}
    try:
        return r.json()
    except ValueError:
        return {"ok": True, "status": r.status_code, "text": r.text[:2000]}

def _progress(done: int, total: Optional[int]) -> None:
    """Between pages of an all_pages fetch: tell the MCP client how far along it is, if it asked."""
    from unifi_mcp.mcp_features import report_progress
    report_progress(done, total)

# ========= Site Manager (api.ui.com) =========
def cloud_call(method: str, path: str, path_params: Optional[Dict[str, Any]] = None,
               query: Optional[Dict[str, Any]] = None, body: Any = None, all_pages: bool = False) -> Any:
    url = CLOUD_BASE + build_path(path, path_params or {})
    resp = _request(method, url, query, body)
    if not all_pages or method != "GET" or not isinstance(resp, dict):
        return resp
    # Site Manager pages with nextToken
    items: List[Any] = list(resp.get("data", []))
    params = dict(query or {})
    while resp.get("nextToken") and len(items) < MAX_ITEMS:
        _progress(len(items), None)
        params["nextToken"] = resp["nextToken"]
        resp = _request(method, url, params)
        items.extend(resp.get("data", []))
    out: Dict[str, Any] = {"data": items[:MAX_ITEMS], "count": min(len(items), MAX_ITEMS)}
    if len(items) > MAX_ITEMS or resp.get("nextToken"):
        out["truncated"] = True
        out["note"] = (f"Stopped at {MAX_ITEMS} items (UNIFI_MAX_ITEMS). Narrow the request, or page on "
                       "with next_token.")
        if resp.get("nextToken") and len(items) <= MAX_ITEMS:
            out["nextToken"] = resp["nextToken"]
    return out

# ========= Console / site discovery =========
_console_id: Optional[str] = UNIFI_CONSOLE_ID or None
_site_id: Optional[str] = UNIFI_SITE_ID or None

def list_consoles() -> List[Dict[str, Any]]:
    hosts = cloud_call("GET", "/v1/hosts", all_pages=True).get("data", [])
    out = []
    for h in hosts:
        state = h.get("reportedState") or {}
        out.append({
            "id": h.get("id"),
            "name": state.get("name") or state.get("hostname"),
            "type": h.get("type"),
            "model": (state.get("hardware") or {}).get("shortname"),
            "state": state.get("state"),
        })
    return out

def console_id() -> str:
    """UNIFI_CONSOLE_ID, or the only console on the account."""
    global _console_id
    if _console_id:
        return _console_id
    consoles = [c for c in list_consoles() if c["type"] == "console"]
    if len(consoles) == 1:
        _console_id = consoles[0]["id"]
        return _console_id
    if not consoles:
        raise UniFiHTTPError("No consoles on this UniFi account. Check that the API key belongs to the "
                             "account that owns the console and that remote management is on.")
    raise UniFiHTTPError("Several consoles found; set UNIFI_CONSOLE_ID to one of: "
                         + ", ".join(f"{c['name']} = {c['id']}" for c in consoles))

def network_base() -> str:
    if LOCAL:
        return LOCAL_URL + NETWORK_PREFIX
    return f"{CLOUD_BASE}/v1/connector/consoles/{_segment('consoleId', console_id())}{NETWORK_PREFIX}"

def default_site_id() -> str:
    """UNIFI_SITE_ID, the only site, or the site whose internalReference is 'default'."""
    global _site_id
    if _site_id:
        return _site_id
    sites = _request("GET", f"{network_base()}/v1/sites", {"limit": 200}).get("data", [])
    if len(sites) == 1:
        _site_id = sites[0]["id"]
    else:
        match = [s for s in sites if s.get("internalReference") == "default"]
        if not match:
            raise UniFiHTTPError("Several sites found; pass site_id or set UNIFI_SITE_ID to one of: "
                                 + ", ".join(f"{s.get('name')} = {s.get('id')}" for s in sites))
        _site_id = match[0]["id"]
    return _site_id

# ========= Network API (through the cloud connector) =========
def network_call(method: str, path: str, path_params: Optional[Dict[str, Any]] = None,
                 query: Optional[Dict[str, Any]] = None, body: Any = None, all_pages: bool = False,
                 page_max: int = 200, max_items: Optional[int] = None) -> Any:
    path_params = dict(path_params or {})
    if "{siteId}" in path and not path_params.get("siteId"):
        path_params["siteId"] = default_site_id()
    url = network_base() + build_path(path, path_params)
    params = dict(query or {})
    if all_pages and method == "GET":
        # Fewer round trips: fetch the largest page the endpoint allows
        params["limit"] = page_max
    resp = _request(method, url, params, body)
    if not all_pages or method != "GET" or not isinstance(resp, dict) or "totalCount" not in resp:
        return resp
    # Network API pages with offset/limit/totalCount
    cap = MAX_ITEMS if max_items is None else max_items
    start = params.get("offset") or 0
    total = resp.get("totalCount", 0)
    items: List[Any] = list(resp.get("data", []))
    while start + len(items) < total and len(items) < cap and resp.get("count", 0) > 0:
        _progress(len(items), min(total - start, cap))
        params["offset"] = start + len(items)
        resp = _request(method, url, params)
        total = resp.get("totalCount", total)
        items.extend(resp.get("data", []))
    out: Dict[str, Any] = {"offset": start, "count": min(len(items), cap), "totalCount": total, "data": items[:cap]}
    if start + out["count"] < total:
        out["truncated"] = True
        out["note"] = (f"Returned {out['count']} of {total - start} items from offset {start}; stopped at "
                       f"{cap} (UNIFI_MAX_ITEMS). Add a filter, or call again with offset={start + out['count']}.")
    return out

# ========= Other console applications (Protect) through the cloud connector =========
def app_base(app: str) -> str:
    if LOCAL:
        return LOCAL_URL + APP_PREFIX[app]
    return f"{CLOUD_BASE}/v1/connector/consoles/{_segment('consoleId', console_id())}{APP_PREFIX[app]}"

_APP_PRESENT: Dict[str, bool] = {}

def app_present(app: str) -> bool:
    """Whether the console answers the application's API (a cheap info call, remembered)."""
    if app not in _APP_PRESENT:
        try:
            _request("GET", app_base(app) + APP_INFO[app])
            _APP_PRESENT[app] = True
        except UniFiHTTPError as e:
            if not re.search(r"-> 404\b", str(e)):
                raise
            _APP_PRESENT[app] = False
    return _APP_PRESENT[app]

def app_call(app: str, method: str, path: str, path_params: Optional[Dict[str, Any]] = None,
             query: Optional[Dict[str, Any]] = None, body: Any = None, binary: bool = False,
             upload: Optional[Dict[str, Any]] = None) -> Any:
    """A Protect or InnerSpace call. binary returns (bytes, content type); upload is {name, data, mime}, sent as multipart."""
    url = app_base(app) + build_path(path, path_params or {})
    files = {"file": (upload["name"], upload["data"], upload["mime"])} if upload else None
    try:
        return _request(method, url, query, body, binary=binary, files=files)
    except UniFiHTTPError as e:
        if re.search(r"-> 404\b", str(e)) and path != APP_INFO[app] and not app_present(app):
            raise UniFiHTTPError(f"{APP_NAME[app]} isn't running on this console, or the cloud connector can't reach it "
                                 f"(GET {APP_INFO[app]} answers 404). Install or start it, or remove {app} from "
                                 "UNIFI_APIS.") from None
        raise

def protect_call(*args: Any, **kwargs: Any) -> Any:
    return app_call("protect", *args, **kwargs)

def paginate(path: str, site_id: Optional[str] = None, filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every item of a Network list endpoint, for the helpers that summarize a whole site (no cap)."""
    resp = network_call("GET", path, {"siteId": site_id}, {"offset": 0, "limit": 200, "filter": filter},
                        all_pages=True, max_items=10**9)
    return resp.get("data", [])
