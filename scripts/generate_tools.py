#!/usr/bin/env python3
"""Generate unifi_mcp/tools.py from the bundled OpenAPI specs.

One MCP tool per API operation, so the server covers every call in the spec.
Re-run after dropping a new spec into specs/ (and updating SPECS below):

    python3 scripts/generate_tools.py
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from unifi_mcp.filters import strip_filter_table
OUT = ROOT / "unifi_mcp" / "tools.py"
COMMANDS = ROOT / "docs" / "commands.md"

# Hand-written tools in unifi_mcp/server.py, listed first in commands.md
HELPERS = [
    ("unifi_health", "Check the API key, console, Network application version and default site."),
    ("get_site_status", "Device states, offline devices, pending firmware and clients by type, in one call."),
    ("search_site", "Find clients and devices by part of a name, MAC or IP."),
    ("clients_by_device", "Clients grouped by the access point or switch they connect through, busiest first."),
    ("port_report", "Port states per switch, copper links slower than rated (a bad cable) unless a UniFi device behind it tops out there, power-limited PoE."),
    ("audit_network", "Read-only security review against a tier (Essentials, Recommended, Hardened): the tier met, gaps with fixes, what it couldn't check."),
    ("plan_network_setup", "Read-only plan for a tier: new segments to create (never moves, edits or deletes) and the other gaps as manual steps."),
    ("preview_change", "Diff a planned update_* or patch_* body against the object as it is now; sends nothing."),
    ("list_operations", "Every API operation this server covers, optionally for one group."),
    ("describe_operation", "Full request-body schema for an API tool, before a create or update."),
]

# Helpers that change the network: registered only with UNIFI_READ_ONLY=false, counted as disruptive.
WRITE_HELPERS = [
    ("apply_network_setup", "Create what plan_network_setup planned, only with its plan_code; Wi-Fi is created off. Returns a run_id."),
    ("undo_network_setup", "Delete exactly what one apply_network_setup run created."),
]

# Helpers and playbooks for the optional APIs, registered only when UNIFI_APIS names the API
OPTIONAL_HELPERS = {
    "protect": [("collect_protect_events", "Listen to Protect's live event feed for a few seconds (motion, rings, smart detections); the API keeps no history.")],
    "innerspace": [("innerspace_offline_aps", "Offline access points from the Network API, placed on their InnerSpace floor plans.")],
    "mobility": [],
}
OPTIONAL_PROMPTS = {
    "protect": [
        ("check_cameras", "list cameras and their state, then a snapshot of the one asked about"),
        ("troubleshoot_camera", "an offline camera: its switch port, PoE power, cable, access point, a snapshot"),
        ("arm_protect", "show arm profiles, confirm, then arm or disarm"),
        ("check_doorbell", "doorbell camera state, a snapshot, and recent rings from the live feed"),
    ],
    "innerspace": [],
    "mobility": [],
}
PROTECT_HELPERS, PROTECT_PROMPTS = OPTIONAL_HELPERS["protect"], OPTIONAL_PROMPTS["protect"]

# Resources and prompt playbooks unifi_mcp/server.py registers; the README lists them and a test checks they match.
RESOURCES = [
    ("unifi://health", "the same report as unifi_health"),
    ("unifi://sites/{site_id}/devices", "every adopted device on a site"),
    ("unifi://sites/{site_id}/clients", "every connected client on a site"),
]
PROMPTS = [
    ("check_unifi_health", "unifi_health, then get_site_status, then a short summary"),
    ("troubleshoot_client", "find the client, its AP or switch, that device's load and port, and the likely cause"),
    ("find_physical_problems", "offline devices, slow cables, power-limited PoE, busy and idle APs"),
    ("check_api_key", "what the key can reach, when it expires, which scopes are missing"),
    ("restart_device", "find the device, confirm, restart"),
    ("change_firewall_safely", "read, schema, confirm, act, check"),
    ("guest_access", "authorize guests, vouchers, list and end Hotspot access"),
    ("audit_network", "review against a tier, explain the gaps, change nothing"),
    ("report_internet_outages", "ISP metrics grouped into incidents: downtime, loss, latency, a timeline for the ISP"),
    ("whats_new", "devices waiting for adoption, newly adopted devices, clients that joined today"),
    ("monthly_review", "firmware, audit gaps, stale firewall rules, VPNs, vouchers, key expiry, outages"),
]

# The one list of bundled specs. The generator, commands.md and the tests all read it.
# To move to a new API version, drop the new spec into specs/ and change "file" here.
SPECS = [
    {"api": "network", "title": "UniFi Network API", "slug": "network",
     "file": "specs/network-v11.1.61.openapi.json", "prefix": "", "skip": set()},
    # The connector operations are the transport the Network tools already use
    {"api": "cloud", "title": "Site Manager API", "slug": "site-manager",
     "file": "specs/site-manager-v1.0.0.openapi.json", "prefix": "cloud_",
     "skip": {"ConnectorGet", "ConnectorPost", "ConnectorPut", "ConnectorPatch", "ConnectorDelete"}},
    # Optional: registered only when UNIFI_APIS includes it. The spec has no operationIds; ids come from
    # method and path, the way developer.ui.com names its pages. The 3 WebSocket subscriptions become
    # the collect_protect_events helper.
    {"api": "protect", "title": "Protect API", "slug": "protect", "optional": True,
     "file": "specs/protect-v7.4.119.openapi.json", "prefix": "protect_", "version": "7.4.119",
     "skip": {"get-v1subscribedevices", "get-v1subscribeevents", "get-v1subscribeupdates"}},
    # Optional, read-only: floor plans and where devices are placed on them. The spec says version 1.
    {"api": "innerspace", "title": "InnerSpace API", "slug": "innerspace", "optional": True,
     "file": "specs/innerspace-v1.3.23.openapi.json", "prefix": "innerspace_", "version": "1.3.23", "skip": set()},
    # Optional: UniFi Mobility routers, at api.ui.com/v1/mobility. Needs a key with the mobility scope.
    {"api": "mobility", "title": "Mobility API", "slug": "mobility", "optional": True,
     "file": "specs/mobility-v1.0.0.openapi.json", "prefix": "mobility_", "skip": set()},
]
OPTIONAL = {e["api"] for e in SPECS if e.get("optional")}

def op_id_of(method: str, path: str, op: dict) -> str:
    """The spec's operationId, or one made from method and path the way developer.ui.com names its pages:
    GET /v1/meta/info -> get-v1metainfo, GET /v1/link-stations/{id} -> get-v1link-stationsid."""
    return op.get("operationId") or f"{method.lower()}-{re.sub(r'[/{}]', '', path.lower())}"

def spec_version(entry: dict) -> str:
    """Version from the spec's info block; the file name has to agree with it."""
    version = json.loads((ROOT / entry["file"]).read_text())["info"]["version"]
    if entry.get("version"):  # Protect says 0.0.0 and InnerSpace 1; developer.ui.com gives the full version
        version = entry["version"]
    if f"-v{version}." not in entry["file"]:
        sys.exit(f"{entry['file']} holds version {version}; rename the file to match")
    return version

def docs_base(entry: dict) -> str:
    return f"https://developer.ui.com/{entry['slug']}/v{spec_version(entry)}"

# Core API tools (Network and Site Manager) not yet run against a real console; the README says so. Empty it after
# a live test.
NOT_LIVE_TESTED: set = set()

# POSTs that only read data
READ_ONLY_POSTS = {"queryISPMetrics"}
# Protect POSTs that act in the physical world, change who is protected, or expose video or audio. The rest
# (a live view, an arm profile, a POS transaction, an uploaded sound or image) only add something.
PROTECT_DESTRUCTIVE = {
    "post-v1camerasidptzpatrolstartslot", "post-v1camerasidptzpatrolstop", "post-v1camerasidptzgotoslot",  # moves cameras
    "post-v1alarm-managerwebhookid",  # fires alarm manager automations
    "post-v1arm-profilesenable", "post-v1arm-profilesdisable",  # arm or disarm the system
    "post-v1externalarm-profilesidactionsarm", "post-v1externalarm-profilesidactionsdisarm",
    "post-v1camerasidrtsps-stream", "post-v1camerasidtalkback-session",  # a video stream URL, live audio to the camera
    "post-v1camerasiddisable-mic-permanently",  # can't be undone; also needs UNIFI_PROTECT_ALLOW_MIC_DISABLE
    "post-v1sirensidplay", "post-v1sirensidtest-sound", "post-v1speakersidtest-sound",  # loud
    "post-v1relaysidoutputsoutputidactivate", "post-v1alarm-hubsidoutputsoutputidtrigger",  # doors, gates, alarms
}
# Tools that also need their own setting, because what they do can't be undone
OPT_IN = {"post-v1camerasiddisable-mic-permanently": "UNIFI_PROTECT_ALLOW_MIC_DISABLE"}
# POSTs that change running state (restart, power-cycle, guest access) or lock someone out
# (a new personal WiFi password stops the old one working within seconds)
DESTRUCTIVE_POSTS = {"executeAdoptedDeviceAction", "executePortAction", "executeConnectedClientAction",
                     "issuePersonalWifiPassword",
                     # Creates that can cut traffic as easily as a delete: a block rule, an overlapping
                     # subnet or VLAN, a Wi-Fi that takes an AP's last slot, a device adopted into this site
                     "createFirewallPolicy", "createAclRule", "createNetwork", "createWifiBroadcast", "adoptDevice"}

# These repeat on every list tool, and the AI reads every tool on every turn, so keep them short.
FILTER_HELP = "Filter, e.g. and(type.eq('WIRED'),name.like('pve*')). Fields: see description."

PARAM_HELP = {
    "siteId": "Site ID; empty = default site.",
    "offset": "Items to skip.",
    "limit": "Page size.",
    "filter": FILTER_HELP,
    "force": "Delete even if other objects still reference it.",
    "pageSize": "Page size.",
    "nextToken": "Token from the previous page.",
    "hostIds[]": "Only these console (host) IDs.",
}

def clean(text: str) -> str:
    """Spec descriptions carry HTML (<details>, <br/>). The filter table is cut to a field list."""
    text = strip_filter_table(text)
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"</?(details|summary)>", " ", text)
    text = text.replace("Filterable properties (click to expand)", "Filterable properties:")
    return " ".join(text.split())

def snake(name: str) -> str:
    name = name.replace("[]", "")
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()

def tool_name(summary: str) -> str:
    words = re.sub(r"[^A-Za-z0-9]+", " ", summary).strip().lower().split()
    return "_".join(words)

def py_type(schema: dict) -> str:
    t = schema.get("type")
    if t == "string" and schema.get("enum"):
        return f"Literal[{', '.join(repr(v) for v in schema['enum'])}]"
    if t == "integer":
        return "int"
    if t == "boolean":
        return "bool"
    if t == "array":
        return "List[str]"
    return "str"

def resolve(spec: dict, schema: dict) -> dict:
    while "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    return schema

def props_of(spec: dict, schema: dict) -> tuple:
    """Merged (properties, required) of an object schema, following allOf."""
    schema = resolve(spec, schema)
    props, required = dict(schema.get("properties", {})), set(schema.get("required", []))
    for part in schema.get("allOf", []):
        p, r = props_of(spec, part)
        props.update(p)
        required |= r
    return props, required

def describe_prop(spec: dict, schema: dict) -> str:
    schema = resolve(spec, schema)
    if "enum" in schema:
        return "|".join(map(str, schema["enum"][:8]))
    if "discriminator" in schema:
        return "one of " + "|".join(schema["discriminator"].get("mapping", {}))
    t = schema.get("type") or ("object" if "properties" in schema or "allOf" in schema else "any")
    if t == "array":
        return f"array of {describe_prop(spec, schema.get('items', {}))}"
    return t

def body_outline(spec: dict, schema: dict, indent: str = "    ") -> list:
    """Short, human-readable outline of a request body for the tool description."""
    schema = resolve(spec, schema)
    lines = []
    disc = schema.get("discriminator")
    if disc:
        lines.append(f"{indent}Set `{disc['propertyName']}` to pick a variant:")
        for key, ref in disc.get("mapping", {}).items():
            props, req = props_of(spec, {"$ref": ref})
            fields = [f"{n}{'*' if n in req else ''}" for n in props if n != disc["propertyName"]]
            lines.append(f"{indent}  {key}" + (f": {', '.join(fields)}" if fields else ""))
        return lines
    props, req = props_of(spec, schema)
    for n, p in props.items():
        desc = (resolve(spec, p).get("description") or "").split("\n")[0][:70]
        lines.append(f"{indent}{n}{'*' if n in req else ''} ({describe_prop(spec, p)})" + (f": {desc}" if desc else ""))
    return lines

# String fields that hold secrets (Wi-Fi passphrases, guest passwords ...). Found in the specs by name, so a new
# secret field in a new API version is picked up by regenerating. unifi_mcp/redact.py hides them in tool results.
SECRET_NAME = re.compile(r"pass(word|phrase)|secret|pre_?shared_?key$|psk$|private_?key", re.I)

def secret_fields(spec: dict) -> set:
    found = set()
    def walk(node):
        if isinstance(node, dict):
            for name, prop in (node.get("properties") or {}).items():
                if SECRET_NAME.search(name) and resolve(spec, prop).get("type") == "string":
                    found.add(name)
                walk(prop)
            for key in ("allOf", "oneOf", "anyOf"):
                for part in node.get(key, []):
                    walk(part)
            walk(node.get("items"))
    for schema in spec.get("components", {}).get("schemas", {}).values():
        walk(schema)
    return found

def body_has_secrets(spec: dict, schema: dict, fields: set, seen: tuple = ()) -> bool:
    """Whether a request body (following refs, variants and arrays) can carry a secret field."""
    if not isinstance(schema, dict):
        return False
    if "$ref" in schema:
        name = schema["$ref"].split("/")[-1]
        if name in seen:
            return False
        return body_has_secrets(spec, spec["components"]["schemas"][name], fields, seen + (name,))
    if any(n in fields for n in (schema.get("properties") or {})):
        return True
    parts = list((schema.get("properties") or {}).values()) + [schema.get("items")]
    parts += [p for k in ("allOf", "oneOf", "anyOf") for p in schema.get(k, [])]
    parts += [{"$ref": r} for r in (schema.get("discriminator") or {}).get("mapping", {}).values()]
    return any(body_has_secrets(spec, p, fields, seen) for p in parts if p)

def operations():
    for entry in SPECS:
        api, spec_file, prefix, skip = entry["api"], entry["file"], entry["prefix"], entry["skip"]
        docs = docs_base(entry)
        spec = json.loads((ROOT / spec_file).read_text())
        for path, item in spec["paths"].items():
            for method, op in item.items():
                if method not in ("get", "post", "put", "patch", "delete") or op_id_of(method, path, op) in skip:
                    continue
                yield api, spec, spec_file, docs, prefix, path, method.upper(), op

def response_schema(spec: dict, op: dict):
    for code in ("200", "201"):
        schema = (((op.get("responses") or {}).get(code) or {}).get("content", {}).get("application/json") or {}).get("schema")
        if schema:
            return resolve(spec, schema)
    return None

RETURNS_FIELDS = 8  # field names per Returns line; every tool's description is read on every turn

def field_list(spec: dict, schema: dict) -> str:
    schema = resolve(spec, schema)
    if schema.get("type") == "array":
        return field_list(spec, schema.get("items", {}))
    names = list(props_of(spec, schema)[0])
    if not names and schema.get("discriminator"):
        return "one of " + ", ".join(schema["discriminator"].get("mapping", {}))
    return ", ".join(names[:RETURNS_FIELDS]) + (", ..." if len(names) > RETURNS_FIELDS else "")

def returns_line(spec: dict, op: dict) -> str:
    """One line naming the fields a call returns, from the spec's 200/201 response."""
    schema = response_schema(spec, op)
    if not schema:
        return ""
    props = props_of(spec, schema)[0]
    if "data" in props and resolve(spec, props["data"]).get("type") == "array":
        fields = field_list(spec, props["data"])
        return f"Returns a page; each item has {fields}." if fields else ""
    if schema.get("type") == "array":
        fields = field_list(spec, schema)
        return f"Returns a list; each item has {fields}." if fields else ""
    fields = field_list(spec, schema)
    return f"Returns {fields}." if fields else ""

HUMAN_WORDS = {"acl": "ACL", "dns": "DNS", "wifi": "Wi-Fi", "mc": "MC", "lag": "LAG", "vpn": "VPN"}

def human(param: str) -> str:
    """switchStackId -> Switch stack, aclRuleId -> ACL rule"""
    base = re.sub(r"Ids?$", "", param.replace("[]", ""))
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", base).lower().split()
    words = [HUMAN_WORDS.get(w, w) for w in words]
    return (words[0][:1].upper() + words[0][1:] + " " + " ".join(words[1:])).strip() if words else ""

# When to pick a tool over a similar one; tools the AI tends to confuse. One short line each.
USE_INSTEAD = {
    "cloud_list_devices": "Devices of every console, from the cloud. For one site's devices with the IDs the Network tools take: list_adopted_devices.",
    "list_adopted_devices": "For states, offline devices and firmware in one call: get_site_status. To find one by name, MAC or IP: search_site.",
    "list_connected_clients": "To find one by name, MAC or IP: search_site. Clients per AP or switch: clients_by_device.",
    "cloud_list_sites": "Sites of every console, from the cloud. The site IDs the Network tools take: list_local_sites.",
    "list_local_sites": "Site IDs for the Network tools; empty site_id means the default site.",
    "cloud_query_isp_metrics": "For every site over a standard window, cloud_get_isp_metrics is simpler.",
}

# ID arguments whose list call isn't one level up the path
ID_SOURCES = {"sourceFirewallZoneId": "list_firewall_zones", "destinationFirewallZoneId": "list_firewall_zones"}

def hints(method: str, op_id: str) -> dict:
    read_only = method == "GET" or op_id in READ_ONLY_POSTS
    destructive = method in ("PUT", "PATCH", "DELETE") or op_id in DESTRUCTIVE_POSTS or op_id in PROTECT_DESTRUCTIVE
    idempotent = method in ("GET", "PUT", "DELETE") or read_only
    return {"read_only": read_only, "destructive": destructive and not read_only, "idempotent": idempotent}

def render() -> str:
    out = [
        "# unifi_mcp/tools.py",
        "# GENERATED by scripts/generate_tools.py from the specs in specs/. Do not edit by hand.",
        "# One function per API operation; unifi_mcp/server.py registers them as MCP tools.",
        "",
        "from typing import Annotated, Any, Dict, List, Literal, Optional",
        "from pydantic import Field",
        "from unifi_mcp.client import app_call, cloud_call, network_call",
        "from unifi_mcp.media import image, upload",
        "",
    ]
    registry = []
    names = set()
    secrets = set()
    for entry in SPECS:
        secrets |= secret_fields(json.loads((ROOT / entry["file"]).read_text()))
    gets = {(a, pth): pre + tool_name(o["summary"]) for a, _, _, _, pre, pth, m, o in operations() if m == "GET"}
    for api, spec, spec_file, docs, prefix, path, method, op in operations():
        op_id = op_id_of(method, path, op)
        name = prefix + tool_name(op["summary"])
        if name in names:
            sys.exit(f"duplicate tool name {name} ({op_id})")
        names.add(name)

        params = [spec["components"]["parameters"][p["$ref"].split("/")[-1]] if "$ref" in p else p for p in op.get("parameters", [])]
        required, optional = [], []
        path_args, query_args = [], []
        for p in params:
            pname, schema = p["name"], p.get("schema", {})
            arg = snake(pname)
            if pname == "filter":
                ptype = "str"
            else:
                ptype = py_type(resolve(spec, schema))
            help_text = PARAM_HELP.get(pname) or (p.get("description") or "").strip() or f"{pname} ({schema.get('format') or schema.get('type', 'string')})"
            if pname == "limit" and "maximum" in schema:
                help_text = f"Page size (max {schema['maximum']})."
            if (p["in"] == "path" or pname in ID_SOURCES) and pname != "siteId":
                # Say where the ID comes from: the list call one level up, e.g. switchStackId <- list_switch_stacks
                source = ID_SOURCES.get(pname) or (gets.get((api, path[:path.index("{" + pname + "}") - 1])) if "{" + pname + "}" in path else None)
                if source and source != name:
                    generic = help_text == f"{pname} ({schema.get('format') or schema.get('type', 'string')})"
                    if pname == "id":  # Protect's bare {id}: name it after the list it comes from
                        thing = re.sub(r"^(protect_|innerspace_|mobility_|cloud_)?(get_all_|get_|list_)", "", source)
                        label = human(snake(thing).replace("_", " ").title().replace(" ", "")).rstrip("s") + " ID"
                    else:
                        label = human(pname) + " ID"
                    help_text = re.sub(r"\s*Obtain from API call:.*$", "", help_text)
                    help_text = (label if generic else help_text.rstrip(".")) + f"; from {source}."
            ann = f"Annotated[{ptype}, Field(description={help_text!r})]"
            (path_args if p["in"] == "path" else query_args).append((pname, arg))
            if p.get("required") and pname != "siteId":
                required.append(f"{arg}: {ann}")
            elif pname == "siteId":
                optional.insert(0, f"{arg}: Annotated[Optional[str], Field(description={help_text!r})] = None")
            else:
                default = schema.get("default")
                optional.append(f"{arg}: Annotated[Optional[{ptype}], Field(description={help_text!r})] = {default!r}")

        body_ref = None
        content = (op.get("requestBody") or {}).get("content", {})
        body_schema = content.get("application/json", {}).get("schema")
        multipart = "multipart/form-data" in content
        if multipart:
            mimes = re.findall(r"(?:image|audio)/[\w.+-]+", content["multipart/form-data"]["schema"].get("description", ""))
            required += ["file_base64: Annotated[str, Field(description='The file, base64-encoded. At most 10 MB (the cloud connector limit).')]",
                         "file_name: Annotated[str, Field(description='File name, e.g. chime.mp3.')]",
                         f"mime_type: Annotated[Literal[{', '.join(repr(m) for m in mimes)}], Field(description='The file type.')]"]
        binary = any(c.startswith("image/") for c in ((op.get("responses") or {}).get("200") or {}).get("content", {}))
        if body_schema is not None:
            body_ref = body_schema.get("$ref")
            required.append("body: Annotated[Dict[str, Any], Field(description='JSON request body. "
                            "Fields are listed in the tool description; describe_operation returns the full schema.')]")
        paged = method == "GET" and any(a in ("offset", "nextToken") for a, _ in query_args)
        if paged:
            optional.append("all_pages: Annotated[bool, Field(description='Fetch all pages, up to UNIFI_MAX_ITEMS.')] = False")
        page_max = next((p.get("schema", {}).get("maximum") for p in params if p["name"] == "limit"), None)

        h = hints(method, op_id)
        doc = [op["summary"].rstrip(".") + "."]
        if op.get("description"):
            doc.append(clean(op["description"]))
        if method == "GET":
            line = returns_line(spec, op)
            if line:
                doc.append(line)
            detail = next((n for (a, pth), n in gets.items() if a == api and re.fullmatch(re.escape(path) + r"/\{[^/]+\}", pth)), None)
            if detail and paged:
                doc.append(f"One item in full: {detail}.")
        if name in USE_INSTEAD:
            doc.append(USE_INSTEAD[name])
        doc.append(f"{method} {path}")
        if body_schema is not None:
            doc.append("Body fields (* = required):")
            doc.extend(body_outline(spec, body_schema))

        call = {"network": "network_call", "protect": "app_call", "innerspace": "app_call"}.get(api, "cloud_call")
        app_arg = f"{api!r}, " if call == "app_call" else ""
        path_dict = ", ".join(f"{n!r}: {a}" for n, a in path_args)
        query_dict = ", ".join(f"{n!r}: {a}" for n, a in query_args)
        out.append(f"def {name}({', '.join(required + optional)}) -> Any:")
        out.append('    """' + "\n    ".join(line.replace('"""', "'''").replace("\\", "\\\\") for line in doc) + '\n    """')
        out.append(f"    return {'image(' if binary else ''}{call}({app_arg}{method!r}, {path!r}, {{{path_dict}}}, {{{query_dict}}}"
                   + (", body" if body_schema is not None else "")
                   + (", upload=upload(file_base64, file_name, mime_type)" if multipart else "")
                   + (", binary=True)" if binary else "")
                   + (", all_pages=all_pages" if paged else "")
                   + (f", page_max={page_max}" if paged and page_max and api == "network" else "") + ")")
        out.append("")
        registry.append({
            "name": name, "api": api, "method": method, "path": path, "operation_id": op_id,
            "summary": op["summary"], "tag": (op.get("tags") or [""])[0], "spec": spec_file,
            "docs": f"{docs}/{op_id.lower()}",
            "body_has_secrets": body_schema is not None and body_has_secrets(spec, body_schema, secret_fields(spec)),
            "body_schema": body_ref, "optional": api in OPTIONAL, "opt_in": OPT_IN.get(op_id), **h,
        })

    out.append("OPERATIONS: List[Dict[str, Any]] = [")
    for r in registry:
        out.append(f"    {r!r},")
    out.append("]")
    out.append("")
    out.append("FUNCTIONS = {op['name']: globals()[op['name']] for op in OPERATIONS}")
    out.append("")
    out.append("# String fields the specs use for secrets; unifi_mcp/redact.py hides them in tool results")
    out.append(f"SECRET_FIELDS = {sorted(secrets)!r}")
    out.append("")
    return "\n".join(out), registry

def render_commands(registry: list) -> str:
    out = [
        "# UniFi MCP Server: command reference",
        "",
        "<!-- GENERATED by scripts/generate_tools.py. Do not edit by hand. -->",
        "",
        f"{len(HELPERS) + len(WRITE_HELPERS) + sum(not r['optional'] for r in registry)} tools: {len(HELPERS) + len(WRITE_HELPERS)} helpers plus one tool for every operation in the "
        + " and the ".join(f"{e['title']} v{spec_version(e)}" for e in SPECS if not e.get("optional")) + ". "
        + " ".join(f"With `UNIFI_APIS={e['api']}`, {sum(r['api'] == e['api'] for r in registry) + len(OPTIONAL_HELPERS[e['api']])} more for the "
                   f"{e['title']} v{spec_version(e)}." for e in SPECS if e.get("optional")) + " "
        "**Changes** means the tool can change your network; with `UNIFI_READ_ONLY=true` those tools are not registered.",
        "",
        "## Helpers",
        "",
        "| Tool | What it does |",
        "|---|---|",
    ]
    out += [f"| `{n}` | {d} |" for n, d in HELPERS]
    out += [f"| `{n}` | {d} **Changes** (write mode only). |" for n, d in WRITE_HELPERS]
    for api, title in (("network", "Network API (through the cloud connector)"), ("cloud", "Site Manager API (api.ui.com)"),
                       ("protect", "Protect API (through the cloud connector; only with `UNIFI_APIS=protect`)"),
                       ("innerspace", "InnerSpace API (through the cloud connector; only with `UNIFI_APIS=innerspace`)"),
                       ("mobility", "Mobility API (api.ui.com; only with `UNIFI_APIS=mobility`)")):
        ops = [r for r in registry if r["api"] == api]
        out += ["", f"## {title}", ""]
        if OPTIONAL_HELPERS.get(api):
            out += ["| Tool | What it does |", "|---|---|"] + [f"| `{n}` | {d} |" for n, d in OPTIONAL_HELPERS[api]] + [""]
        for tag in dict.fromkeys(r["tag"] for r in ops):
            out += [f"### {tag}", "", "| Tool | Call | Changes |", "|---|---|---|"]
            for r in (r for r in ops if r["tag"] == tag):
                change = "no" if r["read_only"] else ("**yes**" if r["destructive"] else "yes")
                out.append(f"| `{r['name']}` | `{r['method']} {r['path']}` | {change} |")
            out.append("")
    out += ["", "**yes** in bold: deletes, replaces, restarts or otherwise disrupts something.", ""]
    return "\n".join(out)

# ========= docs/safety.svg =========
# One tile per registered tool, in registry order (helpers first), colored by its hints.
# When UNIFI_READ_ONLY flips to true, the tiles that can change the network fade out.
SAFETY_SVG = ROOT / "docs" / "safety.svg"
READ, CREATE, DISRUPT = "#1f7cff", "#ffb02e", "#ff5c8a"

def render_safety_svg(registry: list) -> str:
    registry = [r for r in registry if not r["optional"]]
    kinds = [READ] * len(HELPERS) + [DISRUPT] * len(WRITE_HELPERS) + [READ if r["read_only"] else DISRUPT if r["destructive"] else CREATE for r in registry]
    total, read = len(kinds), kinds.count(READ)
    create, disrupt = kinds.count(CREATE), kinds.count(DISRUPT)
    change = create + disrupt
    desc = (f"{total} tool tiles: {read} that only read, {create} that create something harmless, and {disrupt} that "
            f"can disrupt the network (delete, replace, restart, or a risky create). When UNIFI_READ_ONLY is true, the "
            f"default, the {change} tiles that can change the network fade out and the count drops from {total} tools "
            f"to {read}.")
    step = min(0.45, 13.95 / max(change - 1, 1))
    cols = -(-total // 3)
    x0 = (960 - ((cols - 1) * 28 + 22)) // 2
    head = "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 960 330\" width=\"960\" height=\"330\" role=\"img\" aria-labelledby=\"t d\">\n  <title id=\"t\">Read-only mode</title>\n  <desc id=\"d\">{desc}</desc>\n  <defs><linearGradient id=\"title\" x1=\"0\" x2=\"1\"><stop offset=\"0\" stop-color=\"#1f7cff\"/><stop offset=\".6\" stop-color=\"#3ec7ff\"/><stop offset=\"1\" stop-color=\"#b58cff\"/></linearGradient></defs>\n  <style>\n    text { font-family: ui-sans-serif, system-ui, -apple-system, \"Segoe UI\", sans-serif; fill: #e6ebf5; }\n    .muted { fill: #8b96ad; }\n    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }"
    out = [head.replace("{desc}", desc)]
    for i in range(change):
        a = 33 + i * step
        out.append(f"    @keyframes w{i} {{ 0%,{a:.2f}% {{ opacity: 1; transform: scale(1); }} {a + 3:.2f}%,84.00% {{ opacity: .1; "
                   f"transform: scale(.6); }} 89.00%,100% {{ opacity: 1; transform: scale(1); }} }} .w{i} {{ animation: w{i} "
                   "9.0s infinite; transform-box: fill-box; transform-origin: center; }")
    out += [
        "    @keyframes track { 0%,28% { fill: #2a3550; } 31%,84% { fill: #3ddc84; } 87%,100% { fill: #2a3550; } } .track { animation: track 9.0s infinite; }",
        "    @keyframes knob { 0%,28% { transform: translateX(0); } 31%,84% { transform: translateX(24px); } 87%,100% { transform: translateX(0); } } .knob { animation: knob 9.0s infinite; }",
        "    @keyframes off { 0%,28% { opacity: 1; } 30%,85% { opacity: 0; } 87%,100% { opacity: 1; } } .off { animation: off 9.0s infinite; }",
        "    @keyframes on { 0%,28% { opacity: 0; } 30%,85% { opacity: 1; } 87%,100% { opacity: 0; } } .on { animation: on 9.0s infinite; }",
        "    @keyframes nall { 0%,46% { opacity: 1; } 49%,85% { opacity: 0; } 89%,100% { opacity: 1; } } .nall { animation: nall 9.0s infinite; }",
        "    @keyframes nread { 0%,46% { opacity: 0; } 49%,85% { opacity: 1; } 89%,100% { opacity: 0; } } .nread { animation: nread 9.0s infinite; }",
        "    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }",
        "  </style>",
        '  <rect width="960" height="330" rx="20" fill="#0f1420"/>',
        '  <text x="40" y="62" font-size="34" font-weight="800" style="fill:url(#title)">Read-only mode</text>',
        '  <text x="42" y="90" font-size="15" class="muted">One setting turns off every tool that could change your network.</text>',
        "",
        '  <rect x="604" y="38" width="316" height="44" rx="12" fill="#161d2b" stroke="#2c3750"/>',
        '  <text x="620" y="65" font-size="14" class="mono" style="fill:#8fbfff">UNIFI_READ_ONLY=</text>',
        '  <text class="off mono" x="760" y="65" font-size="14" style="fill:#e6ebf5">false</text>',
        '  <text class="on mono" x="760" y="65" font-size="14" style="fill:#3ddc84;opacity:0">true</text>',
        '  <rect class="track" x="852" y="47" width="52" height="26" rx="13" fill="#2a3550"/>',
        '  <circle class="knob" cx="865" cy="60" r="10" fill="#e6ebf5"/>',
        "",
    ]
    w = 0
    for i, color in enumerate(kinds):
        x, y = x0 + (i % cols) * 28, 128 + (i // cols) * 28
        cls = ""
        if color != READ:
            cls, w = f'class="w{w}" ', w + 1
        out.append(f'  <rect {cls}x="{x}" y="{y}" width="22" height="22" rx="5" fill="{color}"/>')
    out += [
        "",
        f'  <text class="nall" x="80" y="262" font-size="30" font-weight="800">{total} tools</text>',
        f'  <text class="nread" x="80" y="262" font-size="30" font-weight="800" style="fill:#3ddc84;opacity:0">{read} tools</text>',
        '  <text x="240" y="262" font-size="14" class="muted">registered with your MCP client</text>',
        f'  <rect x="80" y="282" width="14" height="14" rx="3" fill="{READ}"/><text x="102" y="294" font-size="13">{read} only read</text>',
        f'  <rect x="222" y="282" width="14" height="14" rx="3" fill="{CREATE}"/><text x="244" y="294" font-size="13">{create} harmless creates</text>',
        f'  <rect x="396" y="282" width="14" height="14" rx="3" fill="{DISRUPT}"/><text x="418" y="294" font-size="13">{disrupt} delete, replace, restart or risky create</text>',
        "</svg>",
        "",
    ]
    return "\n".join(out)

# ========= docs/hero.svg =========
# The README's first picture. Three scenes on a loop, one per way the server reaches a network (UniFi's cloud,
# the console on the LAN, the demo network); the answers are what the demo network really returns. The counts and
# API versions come from the registry and SPECS, so the picture can't fall behind the build.
HERO_SVG = ROOT / "docs" / "hero.svg"
HERO_SCENES = [  # (route, question, tag, tools, answer lines)
    ("cloud", "Is anything on my network offline?", "you ask", ["get_site_status"],
     ["AP Garage (U6 Mesh) is offline.", "1 firmware update waiting: AP Living Room."]),
    ("local", "Find physical problems on my network.", "playbook · find_physical_problems",
     ["get_site_status", "port_report", "clients_by_device"],
     ["Rack Switch port 7 linked at 10 Mbps: check the cable.", "Port 8 can't give its device all the PoE it asks for."]),
    ("demo", "Audit my network. Does it meet Recommended?", "you ask", ["audit_network"],
     ["Not yet: 2 gaps to Essentials, 5 more to Recommended.", "First fix: DHCP guarding on IoT, Guest and Cameras."]),
]

def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def render_hero_svg(registry: list) -> str:
    c = counts(registry)
    playbooks = len(PROMPTS) + sum(len(p) for p in OPTIONAL_PROMPTS.values())
    versions = [(e["title"].removesuffix(" API").removeprefix("UniFi "), spec_version(e)) for e in SPECS]
    period, n = 13.5, len(HERO_SCENES)
    span = 100 / n

    def scene_kf(name: str, i: int, on: str, off: str) -> str:
        a, b = i * span, (i + 1) * span
        return (f"    @keyframes {name} {{ 0%,{max(a - .01, 0):.2f}% {{ {off} }} {a + 2:.2f}%,{b - 3:.2f}% {{ {on} }} "
                f"{b - 1:.2f}%,100% {{ {off} }} }} .{name} {{ animation: {name} {period}s infinite; }}")

    desc = (f"You ask your AI about your UniFi network and the UniFi MCP Server answers with its tools: {c['total']} by "
            f"default, all {c['network']} UniFi Network API calls among them, and {playbooks} playbooks. It reaches the "
            "console through UniFi's cloud at api.ui.com, straight over the LAN with the console's certificate pinned, "
            "or answers from a made-up demo network. Three examples, answered by the demo network: an offline access "
            "point, a 10 Mbps cable found by the find_physical_problems playbook, and a security audit. Built on "
            "UniFi's current APIs: " + ", ".join(f"{t} v{v}" for t, v in versions) + ".")
    o = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 520" width="960" height="520" role="img" aria-labelledby="t d">',
         "  <title id=\"t\">UniFi MCP Server: ask your UniFi network anything</title>",
         f'  <desc id="d">{_esc(desc)}</desc>',
         '  <defs><linearGradient id="title" x1="0" x2="1"><stop offset="0" stop-color="#1f7cff"/><stop offset=".6" stop-color="#3ec7ff"/>'
         '<stop offset="1" stop-color="#b58cff"/></linearGradient>'
         '<filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="4" result="b"/>'
         '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>',
         "  <style>",
         '    text { font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; fill: #e6ebf5; }',
         "    .muted { fill: #8b96ad; } .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }",
         "    .flow { stroke-dasharray: 6 8; animation: flow 1.1s linear infinite; } @keyframes flow { to { stroke-dashoffset: -28; } }",
         "    .pulse { animation: pulse 2.4s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }",
         "    @keyframes pulse { 0%,100% { opacity: .55; } 50% { opacity: 1; } }"]
    for i, (route, *_rest) in enumerate(HERO_SCENES):
        o.append(scene_kf(f"s{i}", i, "opacity: 1;", "opacity: 0;"))
        o.append(scene_kf(f"h{i}", i, "opacity: 1;", "opacity: 0;"))
        o.append(scene_kf(f"b{i}", i, "stroke: #3ec7ff; fill: #12304a;", "stroke: #2c3750; fill: #161d2b;"))
    o += ["    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } .s1,.s2,.h1,.h2 { opacity: 0 !important; } }",
          "  </style>",
          '  <rect width="960" height="520" rx="20" fill="#0f1420"/>',
          '  <text x="40" y="66" font-size="44" font-weight="800" style="fill:url(#title)">UniFi MCP Server</text>',
          '  <text x="42" y="98" font-size="17" class="muted">Ask your UniFi network anything. Every official API call is a tool.</text>']

    # the conversation, one scene at a time
    o.append('  <rect x="32" y="124" width="420" height="258" rx="16" fill="#131a28" stroke="#2c3750"/>')
    for i, (route, q, tag, tools, answer) in enumerate(HERO_SCENES):
        g = [f'  <g class="s{i}"' + (' style="opacity:0"' if i else "") + ">"]
        qw = len(q) * 8.1 + 32
        g.append(f'    <rect x="{436 - qw:.0f}" y="140" width="{qw:.0f}" height="40" rx="14" fill="#25314a"/>')
        g.append(f'    <text x="{452 - qw:.0f}" y="166" font-size="15">{_esc(q)}</text>')
        g.append(f'    <text x="48" y="204" font-size="11" class="mono muted" letter-spacing=".04em">{_esc(tag)}</text>')
        x, y = 48, 216
        for t in tools:
            w = len(t) * 7.8 + 24
            if x + w > 436:
                x, y = 48, y + 40
            g.append(f'    <rect x="{x:.0f}" y="{y}" width="{w:.0f}" height="30" rx="8" fill="#10243d" stroke="#1f7cff"/>'
                     f'<text x="{x + 12:.0f}" y="{y + 20}" font-size="13" class="mono" style="fill:#8fbfff">{_esc(t)}</text>')
            x += w + 8
        g.append('    <rect x="48" y="300" width="388" height="66" rx="12" fill="#1a2233"/>')
        for k, line in enumerate(answer):
            g.append(f'    <text x="62" y="{326 + k * 24}" font-size="14"' + (' font-weight="600"' if k == 0 else ' class="muted"')
                     + f">{_esc(line)}</text>")
        g.append("  </g>")
        o += g

    # the server, wired to the conversation
    o += ['  <path d="M452 253H492" stroke="#1f7cff" stroke-width="2.5" class="flow" fill="none"/>',
          '  <rect x="492" y="196" width="132" height="114" rx="18" fill="#0f1a2e" stroke="#1f7cff" stroke-width="2.5" filter="url(#glow)" class="pulse"/>',
          '  <rect x="492" y="196" width="132" height="114" rx="18" fill="#0f1a2e" stroke="#1f7cff" stroke-width="2.5"/>',
          '  <text x="558" y="230" text-anchor="middle" font-size="16" font-weight="800">unifi-mcp</text>',
          f'  <text x="558" y="256" text-anchor="middle" font-size="13" class="mono" style="fill:#3ec7ff">{c["total"]} tools</text>',
          f'  <text x="558" y="276" text-anchor="middle" font-size="13" class="mono" style="fill:#b58cff">{playbooks} playbooks</text>',
          '  <text x="558" y="296" text-anchor="middle" font-size="11" class="mono muted">read-only default</text>']

    # three ways in: each lane lights up in its scene
    lanes = {"cloud": (150, "api.ui.com", "the cloud connector"), "local": (253, "your LAN", "console cert pinned"),
             "demo": (356, "demo network", "no key · nothing sent")}
    o.append('  <text x="672" y="132" font-size="11" font-weight="700" class="muted" letter-spacing=".1em">THREE WAYS IN</text>')
    for i, (route, *_rest) in enumerate(HERO_SCENES):
        y, name, sub = lanes[route]
        d = f"M624 253C650 253 648 {y} 672 {y}"
        o.append(f'  <path d="{d}" stroke="#2c3750" stroke-width="2" fill="none"/>')
        o.append(f'  <path class="h{i} flow" d="{d}" stroke="#3ec7ff" stroke-width="2.5" fill="none"' + (' style="opacity:0"' if i else "") + "/>")
        o.append(f'  <rect class="b{i}" x="672" y="{y - 30}" width="176" height="60" rx="12" fill="#161d2b" stroke="#2c3750" stroke-width="2"/>')
        o.append(f'  <text x="690" y="{y - 4}" font-size="15" font-weight="700">{_esc(name)}</text>')
        o.append(f'  <text x="690" y="{y + 17}" font-size="11.5" class="mono muted">{_esc(sub)}</text>')
    # the network the cloud and LAN lanes reach; the demo lane ends in its own made-up one
    o += ['  <path d="M848 150C868 150 866 200 876 204M848 253C864 253 866 236 876 232" stroke="#2c3750" stroke-width="2" fill="none"/>',
          '  <path class="h0 flow" d="M848 150C868 150 866 200 876 204" stroke="#3ec7ff" stroke-width="2.5" fill="none"/>',
          '  <path class="h1 flow" d="M848 253C864 253 866 236 876 232" stroke="#3ec7ff" stroke-width="2.5" fill="none" style="opacity:0"/>',
          '  <rect x="876" y="190" width="64" height="56" rx="10" fill="#1a2233" stroke="#b58cff"/>',
          '  <text x="908" y="214" text-anchor="middle" font-size="12" font-weight="700">your</text>',
          '  <text x="908" y="232" text-anchor="middle" font-size="12" font-weight="700">console</text>',
          '  <path d="M848 356H876" stroke="#2c3750" stroke-width="2" fill="none"/>',
          '  <path class="h2 flow" d="M848 356H876" stroke="#3ec7ff" stroke-width="2.5" fill="none" style="opacity:0"/>',
          '  <rect x="876" y="330" width="64" height="52" rx="10" fill="none" stroke="#8b96ad" stroke-dasharray="4 4"/>',
          '  <text x="908" y="352" text-anchor="middle" font-size="11.5" class="muted">made-up</text>',
          '  <text x="908" y="369" text-anchor="middle" font-size="11.5" class="muted">network</text>']

    # the footer: what it covers, and on which API versions
    stats = [(f"{c['network']}/{c['network']}", "Network API calls"), (str(c["total"]), "tools by default"),
             (str(playbooks), "playbooks"), (str(c["read"]), "read-only out of the box")]
    o.append('  <line x1="32" y1="404" x2="928" y2="404" stroke="#2c3750"/>')
    x = 40
    for big, small in stats:
        o.append(f'  <text x="{x}" y="438" font-size="22" font-weight="800" style="fill:#3ec7ff">{_esc(big)}</text>'
                 f'<text x="{x}" y="456" font-size="11.5" class="muted">{_esc(small)}</text>')
        x += 180
    o.append('  <text x="40" y="494" font-size="11" font-weight="700" class="muted" letter-spacing=".1em">ON UNIFI\'S CURRENT APIS</text>')
    x = 222
    for t, v in versions:
        label = f"{t} v{v}"
        w = len(label) * 6.6 + 16
        o.append(f'  <rect x="{x:.0f}" y="480" width="{w:.0f}" height="22" rx="6" fill="#132a1f" stroke="#3ddc84" stroke-opacity=".6"/>'
                 f'<text x="{x + 8:.0f}" y="495" font-size="11" class="mono" style="fill:#3ddc84">{_esc(label)}</text>')
        x += w + 8
    o += ["</svg>", ""]
    return "\n".join(o)

# ========= README.md =========
# The tool list between the tools markers is generated, and every sentence that states a count is kept in sync.
# Each pattern must match exactly once, so rewording one of those sentences fails here instead of going stale.
README = ROOT / "README.md"
START, END = "<!-- tools:start (generated by scripts/generate_tools.py; don't edit by hand) -->", "<!-- tools:end -->"

def counts(registry: list) -> dict:
    """Counts for what the server registers by default; optional APIs (Protect) are counted apart."""
    everything, registry = registry, [r for r in registry if not r["optional"]]
    api_read = sum(r["read_only"] for r in registry)
    create = sum(not r["read_only"] and not r["destructive"] for r in registry)
    network = [r for r in registry if r["api"] == "network"]
    w = len(WRITE_HELPERS)
    return {"total": len(HELPERS) + w + len(registry), "helpers": len(HELPERS) + w, "network": len(network),
            "groups": len(dict.fromkeys(r["tag"] for r in network)), "cloud": len(registry) - len(network),
            "api": len(registry), "api_read": api_read, "read": api_read + len(HELPERS), "create": create,
            "disrupt": len(registry) - api_read - create + w, "change": len(registry) - api_read + w,
            "api_disrupt": len(registry) - api_read - create,
            "resources": len(RESOURCES), "prompts": len(PROMPTS),
            "skills": len(json.loads((ROOT / "docs" / "agent-card.json").read_text())["skills"]),
            "network_version": spec_version(SPECS[0]),
            "optional": {e["api"]: _optional_counts(e, [r for r in everything if r["api"] == e["api"]]) for e in SPECS if e.get("optional")}}

def _optional_counts(entry: dict, ops: list) -> dict:
    helpers = len(OPTIONAL_HELPERS[entry["api"]])
    return {"total": len(ops) + helpers, "read": sum(r["read_only"] for r in ops) + helpers,
            "create": sum(not r["read_only"] and not r["destructive"] for r in ops),
            "disrupt": sum(r["destructive"] for r in ops), "groups": len(dict.fromkeys(r["tag"] for r in ops)),
            "version": spec_version(entry), "prompts": len(OPTIONAL_PROMPTS[entry["api"]])}

def render_readme_tools(registry: list) -> str:
    c = counts(registry)
    code = lambda names: ", ".join(f"`{n}`" for n in names)
    out = [START, "",
           f"**{c['total']} tools:** {c['helpers']} helpers, {c['network']} Network API tools in {c['groups']} groups, and "
           f"{c['cloud']} Site Manager tools. {c['read']} only read, {c['create']} create something harmless, and "
           f"{c['disrupt']} can disrupt the network. Plus {c['resources']} resources and {c['prompts']} prompt playbooks.",
           "", "| Group | Tools |", "|---|---|",
           f"| **Helpers** ({c['helpers']}) | {code(n for n, _ in HELPERS)}; write mode only: {code(n for n, _ in WRITE_HELPERS)} |"]
    network = [r for r in registry if r["api"] == "network"]
    for tag in dict.fromkeys(r["tag"] for r in network):
        names = [r["name"] for r in network if r["tag"] == tag]
        out.append(f"| **{tag}** ({len(names)}) | {code(names)} |")
    out.append(f"| **Site Manager** ({c['cloud']}) | {code(r['name'] for r in registry if r['api'] == 'cloud')} |")
    out += ["", f"**Resources** ({c['resources']}, read-only, by URI):", ""] + [f"- `{u}`: {d}" for u, d in RESOURCES]
    out += ["", f"**Prompt playbooks** ({c['prompts']}):", ""] + [f"- `{n}`: {d}" for n, d in PROMPTS]
    blurb = {"protect": "can disrupt (arm or disarm, sirens, relays, PTZ, stream and talkback access)",
             "innerspace": "can disrupt", "mobility": "can disrupt (rename a router, replace its LAN and DHCP or its Wi-Fi name and password)"}
    for e in (e for e in SPECS if e.get("optional")):
        api, o = e["api"], c["optional"][e["api"]]
        ops = [r for r in registry if r["api"] == api]
        helpers, prompts = OPTIONAL_HELPERS[api], OPTIONAL_PROMPTS[api]
        parts = [f"{len(helpers)} helper{'s' if len(helpers) != 1 else ''} and"] if helpers else []
        changes = []
        if o["create"]:
            changes.append(f"{o['create']} create something harmless")
        if o["disrupt"]:
            changes.append(f"{o['disrupt']} {blurb[api]}")
        out += ["", f"**With `UNIFI_APIS={api}`: {o['total']} more tools** for UniFi {e['title'].removesuffix(' API')} v{o['version']}: "
                + " ".join(parts + [f"{len(ops)} {e['title']} tools" + (f" in {o['groups']} groups" if o["groups"] > 1 else "") + "."])
                + (f" {o['read']} only read" + (", " + ", and ".join(changes) if changes else "") + "." if changes else " All of them only read.")
                + (f" Plus {len(prompts)} playbooks." if prompts else ""),
                "", "| Group | Tools |", "|---|---|"]
        if helpers:
            out.append(f"| **{e['title'].removesuffix(' API')} helper{'s' if len(helpers) != 1 else ''}** ({len(helpers)}) | {code(n for n, _ in helpers)} |")
        for tag in dict.fromkeys(r["tag"] for r in ops):
            names = [f"`{r['name']}`" + (f" (also needs `{r['opt_in']}=true`)" if r["opt_in"] else "") for r in ops if r["tag"] == tag]
            out.append(f"| **{tag or e['title']}** ({len(names)}) | {', '.join(names)} |")
        if prompts:
            out += ["", f"**{e['title'].removesuffix(' API')} playbooks** ({len(prompts)}):", ""] + [f"- `{n}`: {d}" for n, d in prompts]
    out += ["", END]
    return "\n".join(out)

def current_apis_sentence() -> str:
    names = [f"{e['title'].removesuffix(' API').removeprefix('UniFi ')} v{spec_version(e)}" for e in SPECS]
    return ("**On UniFi's current APIs.** Every tool is built from the newest spec UniFi publishes on developer.ui.com: "
            + ", ".join(names[:-1]) + f" and {names[-1]}. A weekly check compares them with developer.ui.com; "
            "when UniFi ships a newer version, or edits a spec without changing its version, it opens an issue to regenerate the tools.")

# ========= test coverage =========
# What has been run against real hardware and what the automated tests check, one row per area. The README table
# and the site's table are both rendered from this list. Live results are records: change them only after a live run.
COV_START, COV_END = "<!-- coverage:start (generated by scripts/generate_tools.py; don't edit by hand) -->", "<!-- coverage:end -->"
LIVE_MARK = {"yes": "✅ Yes", "partly": "🟡 Partly", "no": "⬜ Not yet", "na": "n/a"}

def test_count() -> int:
    return sum(len(re.findall(r"^\s*def test_", f.read_text(), re.M)) for f in sorted((ROOT / "tests").glob("test_*.py")))

def coverage(registry: list) -> list[dict]:
    c = counts(registry)
    o = c["optional"]
    playbooks = len(PROMPTS) + sum(len(v) for v in OPTIONAL_PROMPTS.values())
    row = lambda area, tools, live, where, auto: {"area": area, "tools": tools, "live": live, "where": where, "auto": auto}
    return [
        row("Network API", c["network"], "yes",
            "All of them, on a UDM Pro: reads on 11.0.81, writes on 11.0.83 (create, change and delete `mcp-test-*` objects; "
            "device, port, client and adoption actions sent a made-up ID), the 6 hotspot guest tools on 11.1.61.",
            "One tool per spec operation; each sends its method and path; paging, retries, path checks, secret redaction, "
            "the confirm-before-impact guards."),
        row("Site Manager API", c["cloud"], "yes",
            "All of them, through the cloud; `cloud_get_api_key_access` again on December 20, 2026.",
            "Method and path; cursor paging stops at `UNIFI_MAX_ITEMS`; key scope and expiry warnings."),
        row("Helpers", c["helpers"], "yes",
            "On Network 11.1.61, December 20, 2026: the 8 that read the network, read-only; `apply_network_setup` and "
            "`undo_network_setup` created and removed 7 disabled test objects. `list_operations` and `describe_operation` "
            "read the bundled specs and make no request.",
            "Audit findings and tiers, setup plans and undo, blast-radius checks, port and client reports, change previews."),
        row("Playbooks", playbooks, "na",
            "Prompts, not calls: each runs the tools tested in the rows above.",
            "Every tool a playbook names exists; a playbook loads only with its tools; the plugin's skills match the playbooks."),
        row(f"Protect API (`UNIFI_APIS=protect`)", o["protect"]["total"], "no",
            "The test console has no Protect; only the answer for a console without Protect was checked live.",
            "Opt-in; physical and access actions marked as disruptive; snapshots come back as images; uploads; the event listener; Protect in the demo."),
        row(f"InnerSpace API (`UNIFI_APIS=innerspace`)", o["innerspace"]["total"], "no",
            "The test key has no InnerSpace scope; only the missing-scope answer was checked live.",
            "Opt-in; paths and hints; the missing-scope message; offline APs placed on their floor plan."),
        row(f"Mobility API (`UNIFI_APIS=mobility`)", o["mobility"]["total"], "no",
            "The test key has no Mobility scope; only the missing-scope answer was checked live.",
            "Opt-in; paths and hints; the missing-scope message."),
        row("Local mode (`UNIFI_LOCAL_URL`)", None, "partly",
            "Against a self-signed HTTPS stand-in for the console; not yet a real console.",
            "A pinned certificate or a CA bundle reaches the console; a wrong fingerprint or an unchecked certificate fails; the URL must be bare HTTPS."),
        row("Demo network (`UNIFI_DEMO=true`)", None, "na",
            "A made-up network by design; the Glama listing runs it too.",
            "The helpers find every planted problem; writes are refused before any request."),
        row("HTTP transport", None, "na", "Runs on your machine; nothing UniFi-side to test.",
            "A token of 32+ characters is required and checked on every request."),
        row("Container image", None, "na", "Built and smoke-tested (amd64) on every change that touches it; releases add arm64.",
            "The same suite runs against the code the image is built from."),
    ]

def render_coverage(registry: list) -> str:
    out = [COV_START, "", f"**Test coverage.** {test_count()} automated tests run on every pull request, with no console and no key; "
           "the live column says what has also been run against real hardware.", "",
           "| Area | Tools | Live on real hardware | What the automated tests check |", "|---|---:|---|---|"]
    for r in coverage(registry):
        live = LIVE_MARK[r["live"]] + ("" if r["live"] == "na" else ". ") + r["where"] if r["live"] != "na" else r["where"]
        out.append(f"| {r['area']} | {r['tools'] if r['tools'] is not None else '–'} | {live} | {r['auto']} |")
    out += ["", COV_END]
    return "\n".join(out)

def render_readme(registry: list, readme: str, safety_desc: str, hero_desc: str) -> str:
    c = counts(registry)
    start, end = readme.find(START), readme.find(END)
    if start < 0 or end < 0:
        sys.exit("README.md is missing the tools:start / tools:end markers")
    readme = readme[:start] + render_readme_tools(registry) + readme[end + len(END):]
    cs, ce = readme.find(COV_START), readme.find(COV_END)
    if cs < 0 or ce < 0:
        sys.exit("README.md is missing the coverage:start / coverage:end markers")
    readme = readme[:cs] + render_coverage(registry) + readme[ce + len(COV_END):]
    subs = [
        (r'badge/tools-\d+-1f7cff" alt="\d+ tools"', f'badge/tools-{c["total"]}-1f7cff" alt="{c["total"]} tools"'),
        (r'Network%20API-\d+%2F\d+%20calls-3ec7ff" alt="All \d+ Network API calls"',
         f'Network%20API-{c["network"]}%2F{c["network"]}%20calls-3ec7ff" alt="All {c["network"]} Network API calls"'),
        (r'badge/playbooks-\d+-b58cff" alt="\d+ prompt playbooks"', f'badge/playbooks-{c["prompts"]}-b58cff" alt="{c["prompts"]} prompt playbooks"'),
        (r"every one of its \d+ calls", f"every one of its {c['network']} calls"),
        (r"One tool for each of the \d+ operations in the UniFi Network API v[\d.]+",
         f"One tool for each of the {c['network']} operations in the UniFi Network API v{c['network_version']}"),
        (r"\d+ Site Manager tools list", f"{c['cloud']} Site Manager tools list"),
        (r"(?:All|\d+ of the) \d+ API tools have been run(?: \([^)]*\))?",
         f"All {c['api']} API tools have been run" if not NOT_LIVE_TESTED else
         f"{c['api'] - len(NOT_LIVE_TESTED)} of the {c['api']} API tools have been run "
         f"({', '.join(f'`{n}`' for n in sorted(NOT_LIVE_TESTED))} not yet)"),
        (r'alt="\d+ tools: \d+ helpers, \d+ Network API tools in \d+ groups, and \d+ Site Manager tools\. \d+ only read, \d+ create something harmless, \d+ can disrupt',
         f'alt="{c["total"]} tools: {c["helpers"]} helpers, {c["network"]} Network API tools in {c["groups"]} groups, and '
         f'{c["cloud"]} Site Manager tools. {c["read"]} only read, {c["create"]} create something harmless, {c["disrupt"]} can disrupt'),
        (r'(<img src="docs/safety\.svg" width="100%" alt=")[^"]*"', lambda m: m.group(1) + safety_desc + '"'),
        (r'(<img src="docs/hero\.svg" width="100%" alt=")[^"]*"', lambda m: m.group(1) + hero_desc + '"'),
        (r"\*\*On UniFi's current APIs\.\*\* [^\n]*", lambda m: current_apis_sentence()),
        (r"registers only the \d+ tools that can't change anything unless", f"registers only the {c['read']} tools that can't change anything unless"),
        (r"\(the default\) registers only the \d+ tools", f"(the default) registers only the {c['read']} tools"),
        (r"\*\*\d+ tools can change your network\.\*\* \d+ create things", f"**{c['change']} tools can change your network.** {c['create']} create things"),
        (r"\. \d+ can disrupt it:", f". {c['disrupt']} can disrupt it:"),
        (r"describes this server to other agents: \d+ skills", f"describes this server to other agents: {c['skills']} skills"),
    ]
    for pattern, repl in subs:
        readme, n = re.subn(pattern, repl, readme)
        if n != 1:
            sys.exit(f"README.md: expected one match for {pattern!r}, found {n}; update the sentence or the pattern")
    return readme

if __name__ == "__main__":
    text, registry = render()
    safety = render_safety_svg(registry)
    safety_desc = re.search(r'<desc id="d">([^<]*)</desc>', safety).group(1)
    hero = render_hero_svg(registry)
    hero_desc = re.search(r'<desc id="d">([^<]*)</desc>', hero).group(1)
    outputs = {OUT: text, COMMANDS: render_commands(registry), SAFETY_SVG: safety, HERO_SVG: hero,
               README: render_readme(registry, README.read_text(), safety_desc, hero_desc)}
    if "--check" in sys.argv:
        stale = [p.name for p, t in outputs.items() if not p.exists() or p.read_text() != t]
        if stale:
            sys.exit(f"out of date: {', '.join(stale)}; run python3 scripts/generate_tools.py")
        print("generated files are up to date")
    else:
        for p, t in outputs.items():
            p.write_text(t)
            print(f"wrote {p.relative_to(ROOT)}")
