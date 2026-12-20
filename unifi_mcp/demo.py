# unifi_mcp/demo.py
# UNIFI_DEMO=true: answer every call from a made-up home network instead of api.ui.com.
# - No API key, no network traffic; always read-only (writes are refused even if UNIFI_READ_ONLY=false)
# - For trying the server (Glama's sandbox, a first look), screenshots, and contributors without UniFi gear
# - Everything here is invented: names, IDs, MACs (locally administered 02:...) and private IPs
# The data is shaped like the official specs, so the helpers (site status, port report, audit) have something to find:
# an offline AP, a firmware update waiting, a cable running at 100 Mbps, a PDU whose 100 Mbps port is expected,
# PoE that is power-limited, a camera network with internet access, Wi-Fi without PMF.

import re, struct, zlib
from typing import Any, Dict, List, Optional, Tuple

CONSOLE = "demo-console-0000000000000000000000000001:1"
SITE = "88f7af54-98f8-306a-a1c7-c9349722b1f6"
NOW = "2026-12-20T09:00:00Z"


def _id(kind: int, n: int) -> str:
    return f"{kind:08x}-0000-4000-8000-{n:012x}"


def _mac(n: int) -> str:
    return "02:d3:00:00:00:%02x" % n


# ========= Devices =========
GATEWAY, SWITCH, AP_LIVING, AP_OFFICE, AP_GARAGE, PDU = (_id(1, n) for n in range(1, 7))


def _port(idx: int, state: str = "UP", speed: Optional[int] = 1000, rated: int = 1000, connector: str = "RJ45",
          poe: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    p = {"idx": idx, "state": state, "connector": connector, "maxSpeedMbps": rated}
    if state == "UP":
        p["speedMbps"] = speed
    if poe:
        p["poe"] = poe
    return p


POE_ON = {"standard": "802.3at", "type": 2, "enabled": True, "state": "UP"}

SWITCH_PORTS = (
    [_port(1, poe=POE_ON), _port(2, poe=POE_ON), _port(3, poe=POE_ON)]  # the three APs
    + [_port(4), _port(5), _port(6, state="DOWN")]
    + [_port(7, speed=10)]  # the office desk: a damaged cable or jack, flagged by port_report
    + [_port(8, poe={**POE_ON, "standard": "802.3bt", "state": "LIMITED"})]  # a camera that wants more power
    + [_port(i, state="DOWN") for i in range(9, 12)]
    + [_port(12, speed=100)]  # the PDU's management port: 100 Mbps is all it has, so it's expected
    + [_port(i, state="DOWN") for i in range(13, 17)]
    + [_port(17, speed=10000, rated=10000, connector="SFP+"), _port(18, state="DOWN", speed=None, rated=10000, connector="SFP+")]
)

DEVICE_DETAILS: Dict[str, Dict[str, Any]] = {
    GATEWAY: {"name": "Gateway", "model": "UDM Pro Max", "ipAddress": "192.168.1.1", "firmwareVersion": "4.4.6",
              "features": {"switching": {}}, "ports": [_port(1, speed=1000), _port(9, speed=10000, rated=10000, connector="SFP+"),
                                                      _port(10, state="DOWN", rated=10000, connector="SFP+"),
                                                      *[_port(i, state="DOWN") for i in range(2, 9)]]},
    SWITCH: {"name": "Rack Switch", "model": "USW Pro 16 PoE", "ipAddress": "192.168.1.2", "firmwareVersion": "7.2.120",
             "features": {"switching": {}}, "ports": SWITCH_PORTS, "uplink": GATEWAY},
    AP_LIVING: {"name": "AP Living Room", "model": "U7 Pro", "ipAddress": "192.168.1.11", "firmwareVersion": "8.0.24",
                "firmwareUpdatable": True, "features": {"accessPoint": {}}, "uplink": SWITCH,
                "ports": [_port(1, speed=2500, rated=2500)]},
    AP_OFFICE: {"name": "AP Office", "model": "U7 Pro", "ipAddress": "192.168.1.12", "firmwareVersion": "8.0.24",
                "features": {"accessPoint": {}}, "uplink": SWITCH, "ports": [_port(1, speed=2500, rated=2500)]},
    AP_GARAGE: {"name": "AP Garage", "model": "U6 Mesh", "ipAddress": "192.168.1.13", "firmwareVersion": "6.6.77",
                "state": "OFFLINE", "features": {"accessPoint": {}}, "uplink": SWITCH, "ports": [_port(1, state="DOWN")]},
    PDU: {"name": "Rack PDU", "model": "USP PDU Pro", "ipAddress": "192.168.1.20", "firmwareVersion": "2.1.11",
          "features": {}, "uplink": SWITCH, "ports": [_port(1, speed=100, rated=100)]},
}


def _device(device_id: str, detail: bool) -> Dict[str, Any]:
    d = DEVICE_DETAILS[device_id]
    n = list(DEVICE_DETAILS).index(device_id) + 1
    out = {
        "id": device_id, "name": d["name"], "model": d["model"], "macAddress": _mac(n), "ipAddress": d["ipAddress"],
        "state": d.get("state", "ONLINE"), "supported": True, "firmwareVersion": d["firmwareVersion"],
        "firmwareUpdatable": d.get("firmwareUpdatable", False),
    }
    if detail:
        out |= {"adoptedAt": "2026-03-14T18:22:05Z", "provisionedAt": "2026-12-01T07:00:00Z",
                "configurationId": f"cfg{n:04d}", "features": d["features"],
                "interfaces": {"ports": d["ports"]} | ({"radios": [{"frequencyGHz": 2.4, "channel": 6},
                                                                    {"frequencyGHz": 5, "channel": 36},
                                                                    {"frequencyGHz": 6, "channel": 37}]}
                                                       if "accessPoint" in d["features"] else {})}
        if d.get("uplink"):
            out["uplink"] = {"deviceId": d["uplink"]}
    else:
        out |= {"features": list(d["features"]), "interfaces": ["ports"] + (["radios"] if "accessPoint" in d["features"] else [])}
    return out


def _statistics(device_id: str) -> Dict[str, Any]:
    n = list(DEVICE_DETAILS).index(device_id) + 1
    return {"uptimeSec": 86400 * (20 + n), "lastHeartbeatAt": NOW, "nextHeartbeatAt": "2026-12-20T09:00:10Z",
            "loadAverage1Min": 0.2 * n, "loadAverage5Min": 0.18 * n, "loadAverage15Min": 0.15 * n,
            "cpuUtilizationPct": 4.0 + 3 * n, "memoryUtilizationPct": 38.5 + n,
            "uplink": {"txRateBps": 1_200_000 * n, "rxRateBps": 4_800_000 * n}}


# ========= Clients =========
_CLIENTS = [
    ("Laptop (Alex)", "WIRELESS", AP_LIVING, 101), ("Phone (Alex)", "WIRELESS", AP_LIVING, 102),
    ("Phone (Sam)", "WIRELESS", AP_LIVING, 103), ("Living Room TV", "WIRELESS", AP_LIVING, 104),
    ("Thermostat", "WIRELESS", AP_LIVING, 105), ("Work Laptop", "WIRELESS", AP_OFFICE, 111),
    ("Office Printer", "WIRELESS", AP_OFFICE, 112), ("Desk PC", "WIRED", SWITCH, 121),
    ("NAS", "WIRED", SWITCH, 122), ("Driveway Camera", "WIRED", SWITCH, 123), ("Phone (remote)", "VPN", None, 201),
]
CLIENTS = [
    {"id": _id(2, i), "name": name, "type": kind, "macAddress": _mac(octet), "connectedAt": "2026-12-20T06:%02d:00Z" % i,
     "ipAddress": f"192.168.{30 if 'Camera' in name else 1}.{octet}" if kind != "VPN" else "192.168.2.2",
     "access": {"type": "DEFAULT"}, **({"uplinkDeviceId": uplink} if uplink else {})}
    for i, (name, kind, uplink, octet) in enumerate(_CLIENTS, 1)
]

# ========= Networks, Wi-Fi, firewall =========
NET_DEFAULT, NET_IOT, NET_GUEST, NET_CAMERAS = (_id(3, n) for n in range(1, 5))
ZONE_INTERNAL, ZONE_EXTERNAL, ZONE_GATEWAY, ZONE_HOTSPOT, ZONE_VPN, ZONE_DMZ, ZONE_IOT = (_id(4, n) for n in range(1, 8))
SYSTEM = {"origin": "SYSTEM_DEFINED"}
USER = {"origin": "USER_DEFINED"}


def _network(nid: str, name: str, vlan: int, subnet: str, zone: str, **extra: Any) -> Dict[str, Any]:
    return {"id": nid, "name": name, "vlanId": vlan, "enabled": True, "management": "GATEWAY", "default": vlan == 1,
            "metadata": SYSTEM if vlan == 1 else USER, "zoneId": zone, "internetAccessEnabled": True,
            "mdnsForwardingEnabled": False, "isolationEnabled": False,
            "ipv4Configuration": {"hostIpAddress": subnet + ".1", "prefixLength": 24,
                                  "dhcpConfiguration": {"mode": "SERVER", "ipAddressRange": {"start": subnet + ".6", "stop": subnet + ".254"}}},
            **extra}


NETWORKS = [
    _network(NET_DEFAULT, "Default", 1, "192.168.1", ZONE_INTERNAL,
             dhcpGuarding={"trustedDhcpServerIpAddresses": ["192.168.1.1"]}),
    _network(NET_IOT, "IoT", 20, "192.168.20", ZONE_IOT, isolationEnabled=True, mdnsForwardingEnabled=True),
    _network(NET_GUEST, "Guest", 40, "192.168.40", ZONE_HOTSPOT, isolationEnabled=True),
    _network(NET_CAMERAS, "Cameras", 30, "192.168.30", ZONE_IOT),  # cameras with internet access: a hardened-tier finding
]


def _wifi(n: int, name: str, net: str, kind: str, pmf: str, **extra: Any) -> Dict[str, Any]:
    return {"id": _id(5, n), "name": name, "type": "STANDARD", "enabled": True, "metadata": USER,
            "network": {"type": "SPECIFIC", "networkId": net},
            "securityConfiguration": {"type": kind, "pmfMode": pmf, "passphrase": f"demo-passphrase-{n}"},
            "broadcastingDeviceFilter": None, "clientIsolationEnabled": False, **extra}


WIFI = [
    _wifi(1, "Demo Home", NET_DEFAULT, "WPA2_WPA3_PERSONAL", "OPTIONAL", mdnsProxyConfiguration={"mode": "AUTO"}),
    _wifi(2, "Demo IoT", NET_IOT, "WPA2_PERSONAL", "DISABLED"),  # PMF off: flagged by the audit
    _wifi(3, "Demo Guest", NET_GUEST, "WPA2_PERSONAL", "OPTIONAL", clientIsolationEnabled=True,
          mdnsProxyConfiguration={"mode": "AUTO"}),
]

ZONES = [
    {"id": ZONE_INTERNAL, "name": "Internal", "networkIds": [NET_DEFAULT], "metadata": SYSTEM},
    {"id": ZONE_EXTERNAL, "name": "External", "networkIds": [], "metadata": SYSTEM},
    {"id": ZONE_GATEWAY, "name": "Gateway", "networkIds": [], "metadata": SYSTEM},
    {"id": ZONE_HOTSPOT, "name": "Hotspot", "networkIds": [NET_GUEST], "metadata": SYSTEM},
    {"id": ZONE_VPN, "name": "Vpn", "networkIds": [], "metadata": SYSTEM},
    {"id": ZONE_DMZ, "name": "Dmz", "networkIds": [], "metadata": SYSTEM},
    {"id": ZONE_IOT, "name": "IoT", "networkIds": [NET_IOT, NET_CAMERAS], "metadata": USER},
]


def _policy(n: int, name: str, src: str, dst: str, action: str, index: int, origin: Dict[str, str] = USER, **extra: Any) -> Dict[str, Any]:
    return {"id": _id(6, n), "name": name, "enabled": True, "index": index, "metadata": origin,
            "action": {"type": action}, "source": {"zoneId": src}, "destination": {"zoneId": dst},
            "ipProtocolScope": {"ipVersion": "IPV4_AND_IPV6"}, "loggingEnabled": False, "reportFlowEnabled": False,
            "ipsecFilter": None, "connectionStateFilter": None, "description": "", "schedule": None, **extra}


POLICIES = [
    _policy(1, "Block IoT to Internal", ZONE_IOT, ZONE_INTERNAL, "BLOCK", 10000, loggingEnabled=True),
    _policy(2, "Allow Internal to IoT", ZONE_INTERNAL, ZONE_IOT, "ALLOW", 10001),
    _policy(3, "Block Guest to Gateway admin", ZONE_HOTSPOT, ZONE_GATEWAY, "BLOCK", 10002),  # not logged: a finding
    _policy(4, "Allow All Traffic", ZONE_INTERNAL, ZONE_EXTERNAL, "ALLOW", 2147483647, SYSTEM),
    _policy(5, "Block All Traffic", ZONE_EXTERNAL, ZONE_INTERNAL, "BLOCK", 2147483647, SYSTEM),
]

VOUCHERS = [
    {"id": _id(7, 1), "code": "0000011111", "name": "Weekend guests", "createdAt": "2026-12-19T10:00:00Z",
     "activatedAt": "2026-12-19T15:30:00Z", "expiresAt": "2026-12-21T15:30:00Z", "expired": False,
     "timeLimitMinutes": 2880, "authorizedGuestLimit": 4, "authorizedGuestCount": 2,
     "dataUsageLimitMBytes": None, "rxRateLimitKbps": None, "txRateLimitKbps": None},
]

# ========= Site Manager =========
HOSTS = [{"id": CONSOLE, "type": "console", "hardwareId": _id(8, 1), "ipAddress": "203.0.113.10", "owner": True,
          "isBlocked": False, "registrationTime": "2026-03-14T18:00:00Z", "lastConnectionStateChange": "2026-12-19T03:12:00Z",
          "latestBackupTime": "2026-12-20T03:00:00Z", "userData": {},
          "reportedState": {"name": "Demo Home", "hostname": "demo-home", "state": "connected",
                            "version": "4.4.6", "hardware": {"shortname": "UDMPROMAX", "name": "UniFi Dream Machine Pro Max"}}}]

CLOUD_SITES = [{"siteId": SITE, "hostId": CONSOLE, "permission": "admin", "isOwner": True,
                "meta": {"name": "default", "desc": "Default", "timezone": "America/Chicago", "gatewayMac": _mac(1)},
                "statistics": {"counts": {"totalDevice": 6, "offlineDevice": 1, "wifiClient": 7, "wiredClient": 3,
                                          "criticalNotification": 0, "pendingUpdateDevice": 1}}}]


def _isp_periods() -> List[Dict[str, Any]]:
    out = []
    for h in range(24):
        out.append({"metricTime": "2026-12-19T%02d:00:00Z" % h, "version": "4.4.6",
                    "data": {"wan": {"avgLatency": 12 + (h % 5), "maxLatency": 31 + (h % 7), "packetLoss": 0 if h != 19 else 2,
                                     "download_kbps": 912_000 - 4000 * (h % 6), "upload_kbps": 41_000, "uptime": 100 if h != 19 else 97,
                                     "downtime": 0 if h != 19 else 60, "ispName": "Example Fiber", "ispAsn": "64500"}}})
    return out


WHOAMI = {"key": {"type": "personal", "expiresAt": None},
          "grants": {"appScope": "all"},
          "reach": [{"surface": "site-manager", "allowed": True, "writes": False},
                    {"surface": "connector", "allowed": True, "writes": True,
                     "applications": ["network", "protect"]},
                    {"surface": "mobility", "allowed": False, "reason": "the demo has no Mobility routers"}]}

# ========= Protect =========
CAMERAS = [
    {"id": _id(9, 1), "modelKey": "camera", "name": "Driveway", "state": "CONNECTED", "mac": _mac(123),
     "isMicEnabled": False, "smartDetectSettings": {"objectTypes": ["person", "vehicle"]}},
    {"id": _id(9, 2), "modelKey": "camera", "name": "Front Door", "state": "CONNECTED", "mac": _mac(124),
     "isMicEnabled": True, "featureFlags": {"isDoorbell": True}},
]


def png(width: int = 64, height: int = 36) -> bytes:
    """A plain grey PNG, standing in for a camera snapshot."""
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * width for _ in range(height))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ========= InnerSpace =========
PLAN = _id(11, 1)
FLOOR_PLANS = [{"id": PLAN, "name": "Ground floor", "ppm": 40, "image_url": f"/v1/assets/{PLAN}/ground-floor.png"}]
PLACED_APS = [{"mac": _mac(n), "name": DEVICE_DETAILS[dev]["name"], "model": DEVICE_DETAILS[dev]["model"],
               "floor_plan_id": PLAN, "x": x, "y": y, "height": 2.7}
              for n, dev, x, y in ((3, AP_LIVING, 220, 140), (4, AP_OFFICE, 610, 180), (5, AP_GARAGE, 880, 420))]


def _innerspace(path: str) -> Any:
    if path == "/v1/floor_plans":
        return {"floor_plans": FLOOR_PLANS}
    if path == "/v1/access_points":
        return {"access_points": PLACED_APS}
    if path == f"/v1/assets/{PLAN}/ground-floor.png":
        return png(320, 180), "image/png"
    raise NotInDemo(path)


# ========= Routing =========
class NotInDemo(Exception):
    pass


def _page(items: List[Any], query: Dict[str, Any]) -> Dict[str, Any]:
    offset, limit = int(query.get("offset") or 0), int(query.get("limit") or 25)
    data = items[offset:offset + limit]
    return {"offset": offset, "limit": limit, "count": len(data), "totalCount": len(items), "data": data}


def _cloud(data: Any) -> Dict[str, Any]:
    return {"data": data, "httpStatusCode": 200, "traceId": "demo"}


def _network_route(path: str, query: Dict[str, Any]) -> Any:
    if path == "/v1/info":
        return {"applicationVersion": "10.1.68"}
    if path == "/v1/sites":
        return _page([{"id": SITE, "internalReference": "default", "name": "Default"}], query)
    m = re.fullmatch(r"/v1/sites/([^/]+)(/.*)?", path)
    if not m or m.group(1) != SITE:
        raise NotInDemo(path)
    rest = m.group(2) or ""
    lists = {"/devices": lambda: [_device(i, False) for i in DEVICE_DETAILS], "/clients": lambda: CLIENTS,
             "/networks": lambda: NETWORKS, "/wifi/broadcasts": lambda: WIFI, "/firewall/zones": lambda: ZONES,
             "/firewall/policies": lambda: POLICIES, "/hotspot/vouchers": lambda: VOUCHERS,
             "/wans": lambda: [{"id": _id(10, 1), "name": "Internet 1"}]}
    if rest in lists:
        return _page(lists[rest](), query)
    m = re.fullmatch(r"/devices/([^/]+)(/statistics/latest)?", rest)
    if m and m.group(1) in DEVICE_DETAILS:
        return _statistics(m.group(1)) if m.group(2) else _device(m.group(1), True)
    for prefix, items in (("/clients/", CLIENTS), ("/networks/", NETWORKS), ("/wifi/broadcasts/", WIFI),
                          ("/firewall/zones/", ZONES), ("/firewall/policies/", POLICIES), ("/hotspot/vouchers/", VOUCHERS)):
        if rest.startswith(prefix):
            hit = next((i for i in items if i["id"] == rest[len(prefix):]), None)
            if hit:
                return hit
    raise NotInDemo(path)


def _cloud_route(path: str, query: Dict[str, Any]) -> Any:
    if path == "/v1/hosts":
        return _cloud(HOSTS)
    if path == f"/v1/hosts/{CONSOLE}":
        return _cloud(HOSTS[0])
    if path == "/v1/sites":
        return _cloud(CLOUD_SITES)
    if path == "/v1/devices":
        return _cloud([{"hostId": CONSOLE, "hostName": "Demo Home", "updatedAt": NOW,
                        "devices": [{"id": i, "name": d["name"], "model": d["model"], "status": "offline" if d.get("state") else "online",
                                     "ip": d["ipAddress"], "version": d["firmwareVersion"]} for i, d in DEVICE_DETAILS.items()]}])
    if path == "/v1/whoami":
        return _cloud(WHOAMI)
    m = re.fullmatch(r"/v1/isp-metrics/(5m|1h)(/query)?", path)
    if m:
        return _cloud([{"metricType": m.group(1), "hostId": CONSOLE, "siteId": SITE, "periods": _isp_periods()}])
    if path == "/v1/sd-wan-configs":
        return _cloud([])
    raise NotInDemo(path)


def _protect(path: str, binary: bool) -> Any:
    if path == "/v1/meta/info":
        return {"applicationVersion": "6.1.79"}
    if path == "/v1/cameras":
        return CAMERAS
    m = re.fullmatch(r"/v1/cameras/([^/]+)(/snapshot)?", path)
    if m:
        cam = next((c for c in CAMERAS if c["id"] == m.group(1)), None)
        if cam:
            return (png(), "image/png") if m.group(2) else cam
    if re.fullmatch(r"/v1/[a-z-]+", path):  # any other Protect list: nothing of that kind in the demo
        return []
    raise NotInDemo(path)


def _list_words() -> set:
    """Last segments of the specs' list paths (devices, acl-rules, switch-stacks ...)."""
    from unifi_mcp.tools import OPERATIONS
    return {op["path"].rstrip("/").rsplit("/", 1)[-1] for op in OPERATIONS
            if op["method"] == "GET" and not op["path"].endswith("}")}


CONNECTOR = re.compile(r"/v1/connector/consoles/[^/]+/proxy/(network|protect|innerspace)/integration(/.*)")


def respond(method: str, path: str, query: Optional[Dict[str, Any]] = None, binary: bool = False) -> Tuple[int, Any]:
    """(status, result) for a request to api.ui.com, path without the host. 404 for anything not in the demo."""
    query = query or {}
    if method != "GET" and not path.endswith("/query"):
        return 405, "The demo network is read-only; nothing was changed."
    try:
        m = CONNECTOR.fullmatch(path)
        if not m:
            return 200, _cloud_route(path, query)
        app, rest = m.groups()
        if app == "network":
            return 200, _network_route(rest, query)
        if app == "protect":
            return 200, _protect(rest, binary)
        return 200, _innerspace(rest)
    except NotInDemo:
        # A list the demo has nothing for (its last segment is a word, not an ID): an empty answer, the way a
        # fresh site answers. Anything else, one object by ID, isn't in the demo.
        if method == "GET" and path.rstrip("/").rsplit("/", 1)[-1] in _list_words():
            if "/proxy/network/" in path:
                return 200, _page([], query)
            if "/proxy/" in path:
                return 200, []
            return 200, _cloud([])
        return 404, f"Not in the demo network: {path}"
