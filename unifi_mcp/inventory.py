# unifi_mcp/inventory.py
# Read-only views that join devices, ports and clients, for questions the raw list tools answer only in pieces:
# "what's on the office switch?", "which AP is busiest?", "is any cable running at 100 Mbps?"

from typing import Any, Dict, List, Optional

import unifi_mcp.client as uc

DEVICES = "/v1/sites/{siteId}/devices"
CLIENTS = "/v1/sites/{siteId}/clients"
# A copper port rated for a gigabit or more that linked at 100 or 10 Mbps almost always means a bad cable,
# a damaged jack or a two-pair run. SFP ports aren't flagged: a 1G module in a 10G cage is normal.
SLOW_COPPER_MBPS = 1000


def _matches(device: Dict[str, Any], query: str) -> bool:
    q = query.lower()
    return any(q in str(device.get(k) or "").lower() for k in ("id", "name", "macAddress", "ipAddress"))


def _pick(devices: List[Dict[str, Any]], query: Optional[str]) -> List[Dict[str, Any]]:
    if not query:
        return devices
    hits = [d for d in devices if _matches(d, query)]
    if not hits:
        raise uc.UniFiHTTPError(f"No adopted device matches {query!r}. search_site or list_adopted_devices lists them.")
    return hits


def _label(device: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": device.get("id"), "name": device.get("name"), "model": device.get("model")}


def clients_by_device(site_id: Optional[str] = None, device: Optional[str] = None) -> Dict[str, Any]:
    """Connected clients grouped by the access point or switch they connect through, busiest first.
    With device, also lists that device's clients."""
    devices = uc.paginate(DEVICES, site_id)
    clients = uc.paginate(CLIENTS, site_id)
    by_id = {d.get("id"): d for d in devices}
    chosen = {d.get("id") for d in _pick(devices, device)} if device else None
    groups: Dict[Any, Dict[str, Any]] = {}
    no_uplink: Dict[str, int] = {}
    for c in clients:
        uplink = c.get("uplinkDeviceId")
        if not uplink:  # VPN and Teleport clients have no uplink device
            no_uplink[c.get("type", "UNKNOWN")] = no_uplink.get(c.get("type", "UNKNOWN"), 0) + 1
            continue
        g = groups.setdefault(uplink, {**_label(by_id.get(uplink, {"id": uplink, "name": "(not adopted here)"})),
                                       "clients": 0, "by_type": {}})
        g["clients"] += 1
        g["by_type"][c.get("type", "UNKNOWN")] = g["by_type"].get(c.get("type", "UNKNOWN"), 0) + 1
        if chosen is not None and uplink in chosen:
            g.setdefault("client_list", []).append(
                {k: c.get(k) for k in ("name", "type", "ipAddress", "macAddress", "connectedAt")})
    rows = sorted(groups.values(), key=lambda g: (-g["clients"], str(g.get("name"))))
    if chosen is not None:
        rows = [g for g in rows if g["id"] in chosen] or [{**_label(by_id[i]), "clients": 0, "by_type": {}} for i in chosen]
    idle = [] if chosen is not None else [
        _label(d) for d in devices if d.get("id") not in groups and "accessPoint" in (d.get("features") or [])]
    out: Dict[str, Any] = {"site_id": site_id or uc.default_site_id(), "total_clients": len(clients), "devices": rows}
    if no_uplink:
        out["no_uplink_device"] = no_uplink
    if idle:
        out["access_points_without_clients"] = idle
    return out


def port_report(site_id: Optional[str] = None, device: Optional[str] = None) -> Dict[str, Any]:
    """Per-device port summary, and the ports worth a look: copper links slower than the port is rated for,
    PoE that is on but not delivering full power, and (for one device) every down port."""
    devices = [d for d in _pick(uc.paginate(DEVICES, site_id), device) if "ports" in (d.get("interfaces") or [])]
    sid = site_id or uc.default_site_id()
    summary, slow, poe_issues, down = [], [], [], []
    for d in devices:
        details = uc.network_call("GET", "/v1/sites/{siteId}/devices/{deviceId}", {"siteId": sid, "deviceId": d["id"]})
        ports = ((details or {}).get("interfaces") or {}).get("ports") or []
        label = {"device": d.get("name"), "device_id": d.get("id")}
        states: Dict[str, int] = {}
        for p in ports:
            states[p.get("state", "UNKNOWN")] = states.get(p.get("state", "UNKNOWN"), 0) + 1
            speed, rated = p.get("speedMbps"), p.get("maxSpeedMbps") or 0
            if (p.get("state") == "UP" and p.get("connector") == "RJ45" and speed
                    and rated >= SLOW_COPPER_MBPS and speed < SLOW_COPPER_MBPS):
                slow.append({**label, "port": p.get("idx"), "speed_mbps": speed, "rated_mbps": rated})
            poe = p.get("poe") or {}
            if poe.get("enabled") and poe.get("state") == "LIMITED":
                poe_issues.append({**label, "port": p.get("idx"), "poe_state": "LIMITED", "standard": poe.get("standard")})
            if device and p.get("state") == "DOWN":
                down.append({**label, "port": p.get("idx"), "connector": p.get("connector")})
        summary.append({**label, "model": d.get("model"), "device_state": d.get("state"), "ports": len(ports),
                        "by_state": states, "poe_ports_on": sum(1 for p in ports if (p.get("poe") or {}).get("enabled"))})
    out: Dict[str, Any] = {"site_id": sid, "devices": summary, "slow_copper_links": slow, "poe_limited": poe_issues}
    if device:
        out["down_ports"] = down
    out["note"] = ("slow_copper_links: an RJ45 port rated 1 Gbps or more that linked below 1 Gbps, usually a cable "
                   "or jack fault; check the run or the client's NIC. poe_limited: the port can't give the device "
                   "all the power it asks for (switch PoE budget, or a device that needs a higher PoE standard).")
    return out
