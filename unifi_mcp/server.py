# unifi_mcp/server.py (main.py in a checkout imports it; installed, it runs as `unifi-cloud-mcp`)
# UniFi MCP Server: the full UniFi Network API + Site Manager (and opt-in Protect, InnerSpace, Mobility)
# - Cloud mode (the default): every call goes to https://api.ui.com with one API key; Network calls use the cloud
#   connector. Local mode (UNIFI_LOCAL_URL): the console on the LAN. Demo mode (UNIFI_DEMO): a made-up network
# - One tool per API operation, generated from the bundled OpenAPI specs (unifi_mcp/tools.py)
# - A few hand-written helpers on top: health, site status, search, describe_operation
# - UNIFI_READ_ONLY=true registers only the tools that never change anything

from typing import Annotated, Any, Dict, List, Literal, Optional
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from pathlib import Path
import inspect, json, re, tomllib

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

import unifi_mcp.client as uc
from unifi_mcp.filters import filter_table
from unifi_mcp.guards import GUARDED
from unifi_mcp.mcp_features import mcp_tool
from unifi_mcp.redact import PLACEHOLDER, _reader, is_secret, redact, wrap as keep_secrets
from unifi_mcp.audit import audit
from unifi_mcp.setup_plan import plan as setup_plan
from unifi_mcp import apply_setup, http_transport, inventory, protect_events
from unifi_mcp.tools import FUNCTIONS, OPERATIONS

from unifi_mcp import paths

# Sent to the MCP client when it connects; most clients show it to the AI. Keep it short: it's read every session.
INSTRUCTIONS = """UniFi network tools, reaching the console """ + {
    "cloud": "through UniFi's cloud connector.", "local": "directly on the local network (local mode: no Site Manager tools).",
    "demo": "of a made-up demo network (UNIFI_DEMO): nothing is real and nothing can change."}[uc.MODE] + """
- Read-only by default: tools that change the network exist only when the user sets UNIFI_READ_ONLY=false. unifi_health says which mode is on.
- Wi-Fi passphrases and guest passwords show as [REDACTED]. Leave [REDACTED] in place in update_wifi_broadcast to keep the current password.
- Before a create or update, call describe_operation for the exact body; update_* tools replace the whole object.
- Confirm with the user before anything that deletes, replaces, restarts or blocks. Restarts and power-cycles that would take other devices down return a confirm_impact code first (or the client asks the user itself); show the user the impact before sending it. Changing the gateway's WAN, the network the console and access points use, or restarting the gateway can cut the connector mid-change with no rollback; suggest doing those on site.
- The API can't reach: IGMP, STP and port modes, BPDU guard, loop protection, port profiles, port VLANs, port forwarding, static or policy routes, UPnP, IDS/IPS, SafeOps, DHCP reservations, the management VLAN, client block or kick, firmware upgrades, backups, admins. Say so instead of trying; the user can change these in the UniFi app."""



def server_version() -> str:
    """This package's version. MCP clients see it in the handshake; without it the MCP library reports its own."""
    try:
        return _pkg_version("unifi-cloud-mcp")
    except PackageNotFoundError:  # a checkout run without installing
        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        try:
            return tomllib.loads(pyproject.read_text())["project"]["version"]
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            return "unknown"


VERSION = server_version()
mcp = FastMCP("unifi", instructions=INSTRUCTIONS, website_url="https://ry-ops.github.io/unifi-mcp-server/")
mcp._mcp_server.version = VERSION

# ========= Generated API tools =========
OPT_INS = {"UNIFI_PROTECT_ALLOW_MIC_DISABLE": lambda: uc.ALLOW_MIC_DISABLE}

# UNIFI_PROFILE=lean: the API tools most questions need. Helpers are always loaded; UNIFI_APIS still adds its APIs.
LEAN = {
    "get_application_info", "list_local_sites", "list_adopted_devices", "get_adopted_device_details",
    "get_latest_adopted_device_statistics", "list_connected_clients", "get_connected_client_details",
    "list_networks", "get_network_details", "list_wifi_broadcasts", "list_firewall_zones", "list_firewall_policies",
    "list_vouchers", "cloud_list_hosts", "cloud_get_api_key_access", "cloud_get_isp_metrics",
    # with UNIFI_READ_ONLY=false: restarts and PoE power-cycles, which the restart_device playbook uses
    "execute_adopted_device_action", "execute_port_action",
}

def _in_profile(op: Dict[str, Any]) -> bool:
    """Whether the profile includes a tool, before read-only mode is applied."""
    if uc.LOCAL and op["api"] in uc.CLOUD_ONLY_APIS:
        return False
    if op["optional"]:
        return op["api"] in uc.APIS
    return uc.PROFILE != "lean" or op["name"] in LEAN

def _registered(op: Dict[str, Any]) -> bool:
    if not _in_profile(op):
        return False
    if uc.READ_ONLY and not op["read_only"]:
        return False
    return not op["opt_in"] or OPT_INS[op["opt_in"]]()

def register_api_tools() -> int:
    count = 0
    for op in OPERATIONS:
        if not _registered(op):
            continue
        mcp.add_tool(
            mcp_tool(keep_secrets(GUARDED.get(op["name"], FUNCTIONS[op["name"]]), op), elicit=op["name"] in GUARDED),
            name=op["name"],
            annotations=ToolAnnotations(
                title=op["summary"],
                readOnlyHint=op["read_only"],
                destructiveHint=op["destructive"],
                idempotentHint=op["idempotent"],
                openWorldHint=True,
            ),
        )
        count += 1
    return count

# ========= Write helpers (only with UNIFI_READ_ONLY=false) =========
def apply_network_setup(
    plan_code: Annotated[str, Field(description="plan_code from plan_network_setup, sent once the user agrees to the plan.")],
    tier: Annotated[Literal["essentials", "recommended", "hardened"], Field(description="The tier the plan was made for.")] = "recommended",
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Create what plan_network_setup planned, only if plan_code still matches. Wi-Fi is created off. Returns a run_id for undo_network_setup."""
    return apply_setup.apply(tier, plan_code, site_id)

def undo_network_setup(
    run_id: Annotated[str, Field(description="run_id an apply_network_setup call returned.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = the site of the run.")] = None,
) -> Dict[str, Any]:
    """Delete exactly what one apply_network_setup run created, newest first; objects renamed since are left alone."""
    return apply_setup.undo(run_id, site_id)

WRITE_HELPERS = {"apply_network_setup": apply_network_setup, "undo_network_setup": undo_network_setup}

def register_write_helpers() -> int:
    if uc.READ_ONLY:
        return 0
    for name, fn in WRITE_HELPERS.items():
        mcp.add_tool(keep_secrets(fn), name=name,
                     annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True))
    return len(WRITE_HELPERS)

# ========= Schema lookup =========
_SPECS: Dict[str, Dict[str, Any]] = {}

def _spec(spec_file: str) -> Dict[str, Any]:
    if spec_file not in _SPECS:
        _SPECS[spec_file] = json.loads(paths.spec(spec_file).read_text())
    return _SPECS[spec_file]

def _inline(spec: Dict[str, Any], node: Any, seen: tuple = (), depth: int = 0, in_variant: bool = False) -> Any:
    """Inline $refs so the caller sees one self-contained schema. Cycles and deep nesting stop at a stub."""
    if isinstance(node, list):
        return [_inline(spec, n, seen, depth, in_variant) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].split("/")[-1]
        if name in seen or depth > 12:
            return {"$ref": node["$ref"], "note": "see above"}
        return _inline(spec, spec["components"]["schemas"][name], seen + (name,), depth + 1, in_variant)
    out = {k: _inline(spec, v, seen, depth, in_variant) for k, v in node.items()}
    mapping = node.get("discriminator", {}).get("mapping")
    if mapping:
        # The base schema only names the discriminator; each variant holds the real fields.
        # Variants nested inside a variant are named, not expanded, to keep the result small.
        if in_variant:
            out["variants"] = sorted(mapping)
        else:
            base = set(out.get("properties", {}))
            out["variants"] = {}
            for key, ref in mapping.items():
                v = _inline(spec, {"$ref": ref}, seen, depth, True)
                if "properties" in v:
                    v["properties"] = {k: p for k, p in v["properties"].items() if k not in base}
                out["variants"][key] = v
    return out

def _op(tool_name: str) -> Dict[str, Any]:
    op = next((o for o in OPERATIONS if o["name"] == tool_name), None)
    if op is None:
        raise uc.UniFiHTTPError(f"Unknown tool {tool_name!r}. Call list_operations to see them all.")
    return op

# ========= Helper tools =========
# Which whoami surface each optional API needs
APP_SURFACE = {"protect": "connector", "innerspace": "connector", "mobility": "mobility"}
KEY_EXPIRY_WARN_DAYS = 14

def key_access(now: Optional[datetime] = None) -> Dict[str, Any]:
    """What the API key is and can reach (Site Manager GET /v1/whoami), with warnings. Empty if whoami fails:
    a console that answers is still healthy, and the next call explains a bad key."""
    try:
        data = (uc.cloud_call("GET", "/v1/whoami") or {}).get("data") or {}
    except Exception:
        return {}
    key, grants = data.get("key") or {}, data.get("grants") or {}
    reach = {r.get("surface"): r for r in data.get("reach") or [] if r.get("surface")}
    out: Dict[str, Any] = {
        "source": uc.KEY_SOURCE, "type": key.get("type"), "expires_at": key.get("expiresAt"),
        "app_scope": grants.get("appScope"),
        "reach": {name: {"allowed": r.get("allowed"), "writes": r.get("writes", False)}
                  | ({"reason": r["reason"]} if not r.get("allowed") and r.get("reason") else {})
                  for name, r in reach.items()},
    }
    warnings = []
    connector = reach.get("connector") or {}
    for app in sorted(uc.APIS):
        surface = reach.get(APP_SURFACE.get(app, ""))
        if surface is None:
            continue
        apps = connector.get("applications")
        if not surface.get("allowed") or (surface is connector and apps is not None and app not in apps):
            warnings.append(f"UNIFI_APIS includes {app}, but this key can't reach it"
                            + (f": {surface['reason']}" if surface.get("reason") else "") + ".")
    if key.get("expiresAt"):
        try:
            left = datetime.fromisoformat(key["expiresAt"].replace("Z", "+00:00")) - (now or datetime.now(timezone.utc))
            if left.days < KEY_EXPIRY_WARN_DAYS:
                warnings.append(f"The API key expires in {max(left.days, 0)} days; make a new one at unifi.ui.com.")
        except ValueError:
            pass
    if warnings:
        out["warnings"] = warnings
    return out

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def unifi_health() -> Dict[str, Any]:
    """Check the API key (type, expiry, what it can reach), the console, the Network application and the default site."""
    out: Dict[str, Any] = {"version": VERSION, "mode": uc.MODE, "read_only": uc.READ_ONLY, "profile": uc.PROFILE}
    if uc.LOCAL:
        out["console_url"] = uc.LOCAL_URL
        out["tls"] = ("pinned certificate" if uc.LOCAL_CERT_SHA256 else "CA bundle" if uc.LOCAL_CA_BUNDLE
                      else "system CAs")
    else:
        out["cloud_base"] = uc.CLOUD_BASE
    if uc.DEMO:
        out["demo"] = ("UNIFI_DEMO=true: every answer comes from a made-up home network, not your UniFi account. "
                       "Nothing is sent anywhere and nothing can be changed. Unset UNIFI_DEMO and add an API key for your own network.")
    if uc.PROFILE == "lean":
        out["profile_note"] = ("UNIFI_PROFILE=lean loads the essential tools only. If a tool you need is missing, "
                               "set UNIFI_PROFILE=mean (every Network and Site Manager tool) or angry (every API) and restart.")
    if uc.READ_ONLY and not uc.DEMO:
        out["read_only_note"] = ("Read-only mode (the default): tools that change the network aren't registered. "
                                 "Set UNIFI_READ_ONLY=false and restart the server to allow changes.")
    access = {} if uc.LOCAL else key_access()  # whoami is a Site Manager call
    if access:
        out["api_key"] = access
    elif uc.LOCAL:
        out["api_key"] = {"source": uc.KEY_SOURCE}
    try:
        if not uc.LOCAL:
            out["consoles"] = uc.list_consoles()
            out["console_id"] = uc.console_id()
        out["network_application"] = uc.network_call("GET", "/v1/info")
        out["default_site_id"] = uc.default_site_id()
        out["ok"] = True
    except Exception as e:
        out["ok"] = False
        out["error"] = str(e)
    return out

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def audit_network(
    tier: Annotated[Literal["essentials", "recommended", "hardened"], Field(description="Target; each includes the ones before it.")] = "recommended",
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Read-only security review against a tier. Returns the highest tier met, gaps with fixes, and not_checked. Findings listed in UNIFI_AUDIT_ACCEPT don't count."""
    return audit(site_id, tier)

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def plan_network_setup(
    tier: Annotated[Literal["essentials", "recommended", "hardened"], Field(description="Target; each includes the ones before it.")] = "recommended",
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Read-only. Plans new segments a tier needs (create only: never moves, edits or deletes) and lists other gaps as manual steps."""
    return setup_plan(site_id, tier)

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def get_site_status(
    site_id: Annotated[Optional[str], Field(description="Site ID. Leave empty to use the default site.")] = None,
) -> Dict[str, Any]:
    """One-call overview of a site: device states, offline devices, pending firmware, clients by type."""
    devices = uc.paginate("/v1/sites/{siteId}/devices", site_id)
    clients = uc.paginate("/v1/sites/{siteId}/clients", site_id)
    by_state: Dict[str, int] = {}
    for d in devices:
        by_state[d.get("state", "UNKNOWN")] = by_state.get(d.get("state", "UNKNOWN"), 0) + 1
    by_type: Dict[str, int] = {}
    for c in clients:
        by_type[c.get("type", "UNKNOWN")] = by_type.get(c.get("type", "UNKNOWN"), 0) + 1
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "site_id": site_id or uc.default_site_id(),
        "devices": {
            "total": len(devices),
            "by_state": by_state,
            "not_online": [{"name": d.get("name"), "model": d.get("model"), "state": d.get("state")}
                           for d in devices if d.get("state") != "ONLINE"],
            "firmware_updatable": [{"name": d.get("name"), "firmwareVersion": d.get("firmwareVersion")}
                                   for d in devices if d.get("firmwareUpdatable")],
        },
        "clients": {"total": len(clients), "by_type": by_type},
    }

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def search_site(
    query: Annotated[str, Field(description="Part of a name, MAC address or IP address.")],
    site_id: Annotated[Optional[str], Field(description="Site ID. Leave empty to use the default site.")] = None,
) -> Dict[str, Any]:
    """Find connected clients and adopted devices whose name, MAC or IP contains the query."""
    q = query.lower()
    def hit(item: Dict[str, Any]) -> bool:
        return any(q in str(item.get(k) or "").lower() for k in ("name", "macAddress", "ipAddress"))
    out = {
        "devices": [d for d in uc.paginate("/v1/sites/{siteId}/devices", site_id) if hit(d)],
        "clients": [c for c in uc.paginate("/v1/sites/{siteId}/clients", site_id) if hit(c)],
    }
    return out if uc.SHOW_SECRETS else redact(out)

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def clients_by_device(
    device: Annotated[Optional[str], Field(description="Part of a device name, MAC, IP or ID; lists its clients.")] = None,
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Connected clients grouped by the AP or switch they connect through, busiest first, plus APs with no clients."""
    out = inventory.clients_by_device(site_id, device)
    return out if uc.SHOW_SECRETS else redact(out)

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def port_report(
    device: Annotated[Optional[str], Field(description="Part of a device name, MAC, IP or ID; also lists its down ports.")] = None,
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Switch and gateway ports: up/down counts, copper links slower than rated (bad cable) unless a UniFi device behind the switch tops out at that speed, power-limited PoE."""
    return inventory.port_report(site_id, device)

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_operations(
    tag: Annotated[Optional[str], Field(description="Only this API group, e.g. Firewall, Clients, WiFi Broadcasts.")] = None,
) -> List[Dict[str, Any]]:
    """Every API operation this server covers, with its tool name, method, path and whether it changes anything."""
    return [
        {k: op[k] for k in ("name", "api", "tag", "method", "path", "summary", "read_only", "destructive")}
        | {"registered": _registered(op)}
        for op in OPERATIONS
        if tag is None or op["tag"].lower() == tag.lower()
    ]

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def describe_operation(
    tool_name: Annotated[str, Field(description="Name of an API tool, e.g. create_firewall_policy.")],
) -> Dict[str, Any]:
    """Full request-body JSON schema of an API tool, with references inlined and the fields of each type-specific variant listed under "variants". For list tools, "filterable_fields" gives each filter field's type and allowed functions. Use before create/update calls or a complex filter."""
    op = _op(tool_name)
    spec = _spec(op["spec"])
    method = spec["paths"][op["path"]][op["method"].lower()]
    body = (method.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
    return {
        **{k: op[k] for k in ("name", "method", "path", "summary", "operation_id", "read_only", "destructive", "docs")},
        "parameters": method.get("parameters", []),
        "filterable_fields": filter_table(method.get("description", "")),
        "request_body_schema": _inline(spec, body) if body else None,
    }

# ========= Change preview =========
def _diff(current: Any, planned: Any, path: str, out: List[Dict[str, Any]], replace: bool) -> None:
    secret = not uc.SHOW_SECRETS and is_secret(path.rsplit(".", 1)[-1])
    if secret and current != planned:  # say that it changes, never to or from what
        out.append({"field": path, "change": "changed", "from": PLACEHOLDER, "to": PLACEHOLDER})
        return
    if isinstance(current, dict) and isinstance(planned, dict):
        for k in planned:
            p = f"{path}.{k}" if path else k
            if k not in current:
                out.append({"field": p, "change": "added", "to": PLACEHOLDER if not uc.SHOW_SECRETS and is_secret(k) else planned[k]})
            else:
                _diff(current[k], planned[k], p, out, replace)
        if replace:
            for k in current:
                if k not in planned and k not in ("id", "metadata"):
                    out.append({"field": f"{path}.{k}" if path else k, "change": "dropped",
                                "from": PLACEHOLDER if not uc.SHOW_SECRETS and is_secret(k) else current[k]})
    elif current != planned:
        out.append({"field": path, "change": "changed", "from": current, "to": planned})

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def preview_change(
    tool_name: Annotated[str, Field(description="An update_* or patch_* tool, e.g. update_network.")],
    body: Annotated[Dict[str, Any], Field(description="The body you plan to send.")],
    ids: Annotated[Dict[str, str], Field(description="The tool's id arguments, e.g. {\"network_id\": \"...\"}.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Diff a planned update against the object as it is now: what changes, and for a PUT what the body would drop. Sends nothing."""
    op = _op(tool_name)
    if op["method"] not in ("PUT", "PATCH"):
        raise uc.UniFiHTTPError(f"{tool_name} is a {op['method']}; preview_change compares update_* and patch_* bodies.")
    reader = _reader(op)
    if reader is None:
        raise uc.UniFiHTTPError(f"{tool_name} has no matching read tool to compare against.")
    wanted = inspect.signature(reader).parameters
    args = {k: v for k, v in ids.items() if k in wanted}
    if "site_id" in wanted:
        args["site_id"] = site_id
    current = reader(**args)
    if not isinstance(current, dict):
        raise uc.UniFiHTTPError(f"{reader.__name__} didn't return an object to compare.")
    changes: List[Dict[str, Any]] = []
    _diff(current, body, "", changes, replace=op["method"] == "PUT")
    out = {"tool": tool_name, "read_with": reader.__name__, "method": op["method"], "changes": changes,
           "note": ("A PUT replaces the object: 'dropped' fields go back to their defaults unless you include them."
                    if op["method"] == "PUT" else "A PATCH changes only the fields you send.")
                   + " Something changed since you last read it? This shows the object as it is now."}
    return out if uc.SHOW_SECRETS else redact(out)

# ========= Resources =========
@mcp.resource("unifi://health")
def health_resource() -> Dict[str, Any]:
    return unifi_health()

@mcp.resource("unifi://sites/{site_id}/devices")
def devices_resource(site_id: str) -> List[Dict[str, Any]]:
    items = uc.paginate("/v1/sites/{siteId}/devices", site_id)
    return items if uc.SHOW_SECRETS else redact(items)

@mcp.resource("unifi://sites/{site_id}/clients")
def clients_resource(site_id: str) -> List[Dict[str, Any]]:
    items = uc.paginate("/v1/sites/{siteId}/clients", site_id)
    return items if uc.SHOW_SECRETS else redact(items)

# ========= Prompt playbooks =========
def check_unifi_health() -> str:
    return ("Call unifi_health to confirm the API key, console and Network application; pass on any api_key warnings "
            "(an app the key can't reach, a key that expires soon) and the profile in use. Then call get_site_status "
            "and summarize offline devices, pending firmware and client counts. If a device is offline or the user "
            "mentions slowness, offer the find_physical_problems playbook; for one device, troubleshoot_client.")

def troubleshoot_client(client: str = "") -> str:
    who = f"the client {client!r}" if client else "the client the user names"
    return (f"Troubleshoot {who}. Read only; change nothing. 1) search_site with part of its name, MAC or IP; if "
            "several match, ask which. 2) get_connected_client_details: wired or wireless, IP, connected since. "
            "3) clients_by_device with the device it connects through (uplinkDeviceId): how busy that access point "
            "or switch is. 4) Wired: port_report for that switch; a link in slow_copper_links means a cable or jack "
            "to check, one in expected_slow_links is as fast as the far end allows. Wireless: "
            "get_latest_adopted_device_statistics for the access point (radio load, uplink rates). 5) get_site_status "
            "for anything else offline or waiting on firmware. End with the most likely cause and one next step. "
            "If a restart would help, say what it would take down and follow restart_device only when the user asks.")

def find_physical_problems() -> str:
    return ("Look for hardware and cabling problems. Read only; change nothing. 1) get_site_status: devices not "
            "online, and firmware waiting. 2) port_report: slow_copper_links (likely bad cables or jacks; give switch "
            "and port), expected_slow_links (mention briefly: as fast as the far end allows), poe_limited (a device "
            "short of power: the switch PoE budget or a device that needs a higher PoE standard). 3) clients_by_device: "
            "the busiest access points, and access_points_without_clients (unplugged, badly placed or not needed). "
            "Group the findings by severity, each with where it is and the one thing to check, and say what the API "
            "can't see (which client is on which switch port, cable length, interference).")

def check_api_key() -> str:
    return ("Explain what the UniFi API key can do. Call cloud_get_api_key_access: the key type, owner, expiry "
            "(none means it never expires; suggest a rotation date), appScope and each reach surface, allowed or "
            "not and why. Then unifi_health for this server's view: profile, read_only, and api_key warnings. Say in "
            "plain words which tools will work, which need another key scope (InnerSpace, Mobility), and that "
            "writes also need UNIFI_READ_ONLY=false. Never ask for or show the key itself.")

def report_internet_outages(days: str = "1") -> str:
    return (f"Report on the internet connection over the last {days} day(s). Read only; change nothing. "
            "1) cloud_get_isp_metrics with type 5m for one day or less, 1h for longer (5m data is kept at least 24 "
            "hours, 1h at least 30 days), and begin_timestamp for the window. 2) From the periods' wan data: "
            "downtime and uptime, packetLoss, avgLatency and maxLatency, download_kbps and upload_kbps. Group the "
            "bad periods into incidents (start, end, what went wrong) and give overall uptime. 3) cloud_list_hosts "
            "for when the console last lost or regained its cloud connection. Separate an ISP outage (loss and downtime on the WAN) from the console being offline (no "
            "data at all). End with a short timeline a user could send their ISP, and one next step.")

def whats_new() -> str:
    return ("Show what is new on the network. Read only; change nothing. 1) list_devices_pending_adoption: devices "
            "waiting to be adopted (model, MAC, IP); say each needs the user to adopt it on purpose. 2) "
            "list_adopted_devices, then get_adopted_device_details for each to find adoptedAt and provisionedAt in "
            "the last 7 days. 3) list_connected_clients with all_pages=true: sort by connectedAt and list the clients "
            "that joined in the last 24 hours, with name, type, IP and MAC; flag any with no name. 4) "
            "list_wifi_broadcasts and list_networks for anything the user may not recognize. Say clearly that the "
            "API shows when a client connected now, not when it was first seen, so a client that reconnected looks "
            "new.")

def monthly_review() -> str:
    return ("Monthly review of the site. Read only; change nothing. 1) get_site_status: offline devices and firmware "
            "waiting. 2) audit_network with tier recommended: the tier met and new gaps. 3) list_firewall_policies: "
            "user-defined policies that are disabled, block without logging, or have no description. 4) "
            "list_vpn_servers and list_site_to_site_vpn_tunnels: what is exposed and what is still in use. 5) "
            "list_vouchers: expired or unused vouchers that can go. 6) cloud_get_api_key_access: when the key "
            "expires. 7) report_internet_outages for the last 30 days in brief (cloud_get_isp_metrics, type 1h). "
            "Give one list of actions, most important first, each with where it is and who should do it. Offer to "
            "fix a finding only when the user asks, through change_firewall_safely or with the planned JSON first.")

def restart_device() -> str:
    return ("Use search_site to find the device, confirm the exact device with the user, then call "
            "execute_adopted_device_action with body {\"action\": \"RESTART\"}.")

def change_firewall_safely() -> str:
    return ("Call list_firewall_zones and list_firewall_policies first. Before creating or updating a policy, call "
            "describe_operation for that tool to get the exact body schema. Show the user the planned JSON and get a "
            "yes before calling create_firewall_policy, update_firewall_policy or patch_firewall_policy. "
            "Use get_user_defined_firewall_policy_ordering to check where a new policy lands.")

def guest_access() -> str:
    return ("To let a guest in: find the device with list_connected_clients (filter by name or macAddress), then call "
            "execute_client_action with {\"action\": \"AUTHORIZE_GUEST_ACCESS\", \"timeLimitMinutes\": 60}. "
            "For many guests, generate_vouchers is usually the better fit. "
            "To see who is on: list_hotspot_guests (filter e.g. authorization.voucherId.eq(<id>) or "
            "macAddress.eq('aa:bb:cc:dd:ee:ff'), lowercase with colons). "
            "To end access: confirm the guests with the user first, then call end_hotspot_guest_access for one guest, or "
            "end_hotspot_guest_access_by_filter for many; that ends at most 500 devices per call, so repeat it until "
            "unauthorizedGuestDeviceCount is 0. issue_personal_wifi_password replaces the guest's current password "
            "within seconds, so confirm before calling it.")

def audit_network_prompt(tier: str = "recommended") -> str:
    return (f"Call audit_network with tier={tier!r} (essentials, recommended or hardened; each includes the ones before "
            "it). Start with the tier the site meets and how many gaps stand between it and the next one. Then go "
            "through the findings tier by tier, high severity first: for each, what it means for this network in one "
            "sentence, the fix, and its id (the user can accept it on purpose in UNIFI_AUDIT_ACCEPT). Mention accepted exceptions briefly. Use segmentation and zone_defaults to explain which networks can reach each other. "
            "End with not_checked, so the user knows what the audit couldn't see; those settings can be checked in the "
            "UniFi app. Don't change anything: offer to fix a finding only when the user asks, and then follow "
            "change_firewall_safely or show the planned JSON first.")

# ========= UniFi Protect (only with UNIFI_APIS=protect) =========
def collect_protect_events(
    seconds: Annotated[int, Field(description="How long to listen, 1-60.", ge=1, le=60)] = 10,
    feed: Annotated[Literal["events", "devices", "updates"], Field(description="events: motion, rings, smart detections; devices: device changes; updates: changes to the model_keys.")] = "events",
    model_keys: Annotated[Optional[List[str]], Field(description="For feed=updates: camera, light, sensor, nvr, event ...")] = None,
) -> Dict[str, Any]:
    """Listen to a live Protect feed for a few seconds and return what arrived (at most 200). The API keeps no history."""
    return protect_events.collect(seconds, feed, model_keys)

def check_cameras(camera: str = "") -> str:
    return ("Call protect_get_all_cameras and summarize each camera's name, state and model; flag any that aren't "
            "CONNECTED. " + (f"Then find the camera named like {camera!r} and " if camera else "If the user named a camera, ")
            + "call protect_get_camera_snapshot for it and describe what the image shows. Change nothing.")

def troubleshoot_camera(camera: str = "") -> str:
    who = f"the camera {camera!r}" if camera else "each camera that isn't CONNECTED"
    return (f"Find out why {who} is offline or unreliable. Read only; change nothing. 1) protect_get_all_cameras: "
            "its state, model and mac. 2) search_site with that MAC: is it on the network as a client, with an IP, "
            "and which switch or access point it connects through (uplinkDeviceId). 3) Wired: port_report for that "
            "switch; poe_limited means the port can't give the camera enough power (the PoE budget, or a camera that "
            "needs 802.3bt), a slow link points at the cable. Wireless: clients_by_device for that access point. "
            "4) get_site_status: is the switch or access point itself offline or waiting on firmware. 5) If it is "
            "CONNECTED, protect_get_camera_snapshot to check it shows a picture. End with the most likely cause; "
            "for a power-cycle of its PoE port, follow restart_device only when the user asks.")

def arm_protect() -> str:
    return ("Call protect_get_all_arm_profiles and show which profile is current and what each one arms. Ask the user "
            "which to use and get a clear yes before protect_set_current_arm_profile, protect_enable_arm_alarm or "
            "protect_disable_arm_alarm: arming starts alarms, sirens and automations, and disarming stops them. "
            "Read the profiles again afterwards to confirm.")

def check_doorbell() -> str:
    return ("Call protect_get_all_cameras and pick the doorbell (featureFlags show a doorbell or a package camera). "
            "Report its state, then call protect_get_camera_snapshot (channel=package as well if hasPackageCamera). "
            "For rings, call collect_protect_events with feed=events: it only hears what happens while it listens, so "
            "say that older rings are in the Protect app.")

PROTECT_PROMPTS = {"check_cameras": check_cameras, "troubleshoot_camera": troubleshoot_camera, "arm_protect": arm_protect,
                   "check_doorbell": check_doorbell}

# ========= UniFi InnerSpace (only with UNIFI_APIS=innerspace) =========
def innerspace_offline_aps(
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
) -> Dict[str, Any]:
    """Devices that aren't online (Network API), placed on their InnerSpace floor plans by MAC, with x/y in plan pixels."""
    devices = uc.network_call("GET", "/v1/sites/{siteId}/devices", {"siteId": site_id}, {}, all_pages=True)["data"]
    down = {(d.get("macAddress") or "").lower(): d for d in devices if d.get("state") != "ONLINE" and d.get("macAddress")}
    aps = uc.app_call("innerspace", "GET", "/v1/access_points").get("access_points", [])
    plans = {p["id"]: p for p in uc.app_call("innerspace", "GET", "/v1/floor_plans").get("floor_plans", [])}
    placed, seen = [], set()
    for ap in aps:
        mac = (ap.get("mac") or "").lower()
        if mac in down:
            seen.add(mac)
            plan = plans.get(ap.get("floor_plan_id"), {})
            placed.append({"name": down[mac].get("name") or ap.get("name"), "mac": mac, "state": down[mac].get("state"),
                           "model": ap.get("model"), "floor_plan": plan.get("name"), "floor_plan_id": ap.get("floor_plan_id"),
                           "x": ap.get("x"), "y": ap.get("y"), "height_m": ap.get("height"), "ppm": plan.get("ppm")})
    return {
        "offline_on_a_plan": placed,
        "offline_not_on_a_plan": [{"name": d.get("name"), "mac": m, "state": d.get("state"), "model": d.get("model")}
                                  for m, d in down.items() if m not in seen],
        "floor_plans": [{"id": p["id"], "name": p.get("name"), "image_url": p.get("image_url")} for p in plans.values()],
        "note": ("x and y are pixels on the plan image (ppm = pixels per meter). To show a plan, call "
                 "innerspace_download_plan_asset_file with its id and the file name at the end of image_url."),
    }

OPTIONAL_HELPERS = {"protect": [collect_protect_events], "innerspace": [innerspace_offline_aps], "mobility": []}
OPTIONAL_PROMPTS = {"protect": PROTECT_PROMPTS, "innerspace": {}, "mobility": {}}

def register_optional() -> int:
    """Helpers and playbooks of the optional APIs named in UNIFI_APIS."""
    count = 0
    for api in sorted(uc.APIS):
        for fn in OPTIONAL_HELPERS[api]:
            mcp.add_tool(keep_secrets(fn), name=fn.__name__, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            count += 1
        for name, fn in OPTIONAL_PROMPTS[api].items():
            if prompt_fits(fn):
                mcp.prompt(name)(fn)
    return count

# ========= Playbooks =========
# The hand-written tools; scripts/generate_tools.py lists the same names (a test checks they match)
HELPER_NAMES = {"unifi_health", "get_site_status", "search_site", "clients_by_device", "port_report", "audit_network",
                "plan_network_setup", "preview_change", "list_operations", "describe_operation",
                "apply_network_setup", "undo_network_setup", "collect_protect_events", "innerspace_offline_aps"}
PROMPTS = {"check_unifi_health": check_unifi_health, "troubleshoot_client": troubleshoot_client,
           "find_physical_problems": find_physical_problems, "check_api_key": check_api_key,
           "restart_device": restart_device, "change_firewall_safely": change_firewall_safely,
           "guest_access": guest_access, "audit_network": audit_network_prompt,
           "report_internet_outages": report_internet_outages, "whats_new": whats_new, "monthly_review": monthly_review}
_WORD = re.compile(r"[a-z][a-z0-9_]+")

def prompt_tools(fn: Any) -> set:
    """Every tool a playbook's text names (with its default arguments)."""
    known = {o["name"] for o in OPERATIONS} | HELPER_NAMES
    return {w for w in _WORD.findall(fn()) if w in known}

def prompt_fits(fn: Any) -> bool:
    """A playbook loads when the profile has every tool it names. Read-only mode doesn't drop it: the playbook
    still explains the steps, and says which need UNIFI_READ_ONLY=false."""
    ops = {o["name"]: o for o in OPERATIONS}
    return all(name in HELPER_NAMES or _in_profile(ops[name]) for name in prompt_tools(fn))

def register_prompts() -> int:
    loaded = [(n, f) for n, f in PROMPTS.items() if prompt_fits(f)]
    for name, fn in loaded:
        mcp.prompt(name)(fn)
    return len(loaded)

# ========= Entrypoint =========
api_tool_count = register_api_tools()
write_helper_count = register_write_helpers()
optional_helper_count = register_optional()
prompt_count = register_prompts()

def _strip_titles(node: Any, in_props: bool = False) -> Any:
    """Drop the "title" pydantic puts on every schema node: it repeats the argument name, and the AI reads
    every byte of every tool on every turn. Property names called "title" are kept."""
    if isinstance(node, list):
        return [_strip_titles(n) for n in node]
    if not isinstance(node, dict):
        return node
    if in_props:
        return {k: _strip_titles(v) for k, v in node.items()}
    return {k: _strip_titles(v, k in ("properties", "$defs", "definitions", "patternProperties"))
            for k, v in node.items() if not (k == "title" and isinstance(v, str))}

for _tool in mcp._tool_manager.list_tools():
    _tool.parameters = _strip_titles(_tool.parameters)

def main() -> None:
    target = {"cloud": uc.CLOUD_BASE, "local": uc.LOCAL_URL, "demo": "a made-up network (UNIFI_DEMO)"}[uc.MODE]
    uc.log(f"UniFi MCP ({uc.MODE}) -> {target}; {api_tool_count} API tools"
           + (f" including {', '.join(uc.APP_NAME[a] for a in sorted(uc.APIS))}" if uc.APIS else "")
           + (" (read-only mode, the default; set UNIFI_READ_ONLY=false to allow changes)" if uc.READ_ONLY
              else " (UNIFI_READ_ONLY=false: tools that change the network are on)"))
    if not uc.UNIFI_API_KEY and not uc.DEMO:
        uc.log(f"No API key: set UNIFI_API_KEY or UNIFI_API_KEY_COMMAND (environment, or {paths.env_file()}); "
               "every call will fail until one is set.")
    if http_transport.transport() == "http":
        http_transport.run(mcp)
    else:
        mcp.run(transport="stdio")

if __name__ == "__main__":
    main()
