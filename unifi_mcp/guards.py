# unifi_mcp/guards.py
# Hand-written wrappers that main.py registers in place of a few generated tools.
#
# force=true on delete_network and delete_wifi_broadcast deletes the object even while other things
# still use it (clients, devices, routes, NAT rules, WANs, Wi-Fi ...), leaving them orphaned. The guard
# shows what would be orphaned and returns a confirm_force code built from it. The delete only runs
# when the caller sends that code back, so the AI has to show the user the list first. If the
# references change between the two calls, the code no longer matches and the guard asks again.

import hashlib, json
from typing import Annotated, Any, Dict, Optional
from pydantic import Field

from unifi_mcp import tools as gen
from unifi_mcp.client import UniFiHTTPError

class UniFiGuardError(UniFiHTTPError):
    """Raised (so the MCP client sees an error, not a success) when force needs confirming. code and arg say what to
    send back to go ahead, and question is the short form to ask the user (unifi_mcp/mcp_features.py elicits it)."""
    def __init__(self, message: str, code: Optional[str] = None, arg: Optional[str] = None, question: str = "") -> None:
        super().__init__(message)
        self.code, self.arg, self.question = code, arg, question or message

CONFIRM_HELP = ("Only with force=true: the code a first force call returned after listing what will be orphaned. "
                "Show that list to the user and get a yes before sending it.")

def _code(impact: Any) -> str:
    return hashlib.sha256(json.dumps(impact, sort_keys=True, default=str).encode()).hexdigest()[:12]

def _refuse(what: str, impact: Dict[str, Any], code: str, wrong: bool) -> None:
    lead = ("confirm_force doesn't match what would be orphaned now (it changed, or the code is wrong). "
            if wrong else "")
    raise UniFiGuardError(
        f"{lead}Not deleted. force=true would delete {what} while other objects still use it. "
        f"Show the user this impact, and if they agree call again with the same arguments plus "
        f"confirm_force={code!r}. Impact: {json.dumps(impact, default=str)}",
        code, "confirm_force", f"Force-delete {what}? Other objects still use it and would be left orphaned. "
                               f"Impact: {json.dumps(impact, default=str)}")

def network_impact(network_id: str, site_id: Optional[str]) -> Dict[str, Any]:
    net = gen.get_network_details(network_id=network_id, site_id=site_id)
    try:
        refs = gen.get_network_references(network_id=network_id, site_id=site_id)
    except UniFiHTTPError as e:
        # Some consoles answer 500 here for certain networks (seen on Network 11.1.61). Not knowing what
        # would be orphaned is never a reason to force, so refuse rather than guess.
        raise UniFiGuardError(
            f"Not deleted. force=true needs the list of what uses network {net.get('name')!r}, and the console "
            f"couldn't provide it ({e}). Delete without force to let the console check references itself, or "
            f"remove what uses the network first.") from None
    used = [
        {"type": r.get("resourceType"), "count": r.get("referenceCount"),
         "ids": [x.get("referenceId") for x in (r.get("references") or [])]}
        for r in (refs.get("referenceResources") or []) if r.get("referenceCount")
    ]
    return {"network": {"id": network_id, "name": net.get("name"), "vlanId": net.get("vlanId")}, "referenced_by": used}

def delete_network(
    network_id: Annotated[str, Field(description="Network ID; from list_networks.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
    force: Annotated[Optional[bool], Field(description="Delete even if other objects still reference it; needs confirm_force.")] = False,
    confirm_force: Annotated[Optional[str], Field(description=CONFIRM_HELP)] = None,
) -> Any:
    """Delete Network.
    Delete an existing network on a site. With force=true the first call doesn't delete: it lists what still uses
    the network (clients, devices, routes, Wi-Fi, NAT rules, SD-WAN, WANs) and returns a confirm_force code.
    Nothing references it? Then force isn't needed and it deletes right away.
    DELETE /v1/sites/{siteId}/networks/{networkId}
    """
    if force:
        impact = network_impact(network_id, site_id)
        if impact["referenced_by"]:
            code = _code(impact)
            if confirm_force != code:
                _refuse(f"network {impact['network']['name']!r}", impact, code, wrong=confirm_force is not None)
    return gen.delete_network(network_id=network_id, site_id=site_id, force=force)

def wifi_impact(wifi_broadcast_id: str, site_id: Optional[str]) -> Dict[str, Any]:
    w = gen.get_wifi_broadcast_details(wifi_broadcast_id=wifi_broadcast_id, site_id=site_id)
    return {
        "wifi_broadcast": {"id": wifi_broadcast_id, "name": w.get("name"), "enabled": w.get("enabled"),
                           "network": w.get("network")},
        "note": "The Network API can't list what uses a Wi-Fi broadcast. Devices connected to it lose Wi-Fi.",
    }

def delete_wifi_broadcast(
    wifi_broadcast_id: Annotated[str, Field(description="Wi-Fi broadcast ID; from list_wifi_broadcasts.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
    force: Annotated[Optional[bool], Field(description="Delete even if other objects still reference it; needs confirm_force.")] = False,
    confirm_force: Annotated[Optional[str], Field(description=CONFIRM_HELP)] = None,
) -> Any:
    """Delete Wifi Broadcast.
    Delete an existing Wifi Broadcast from the specified site. With force=true the first call doesn't delete: it
    shows which broadcast would go and returns a confirm_force code to send back once the user agrees.
    DELETE /v1/sites/{siteId}/wifi/broadcasts/{wifiBroadcastId}
    """
    if force:
        impact = wifi_impact(wifi_broadcast_id, site_id)
        code = _code(impact)
        if confirm_force != code:
            _refuse(f"Wi-Fi broadcast {impact['wifi_broadcast']['name']!r}", impact, code, wrong=confirm_force is not None)
    return gen.delete_wifi_broadcast(wifi_broadcast_id=wifi_broadcast_id, site_id=site_id, force=force)

# ========= Blast radius (3.2.0) =========
# Restarting a device takes down everything that reaches the network through it, and restarting the gateway also
# cuts the cloud connector this server talks through. Power-cycling a PoE port that powers an access point or a
# switch does the same to whatever is behind it. These wrappers work out that impact from the uplink tree
# (every adopted device reports the device it uplinks to) and refuse until the caller sends back a confirm_impact
# code built from it. A restart or power-cycle that can only affect one device and its own clients goes ahead.
# The code covers the devices affected, not client counts, which change from minute to minute.

IMPACT_HELP = "Code a refused first call returned; send it once the user agrees."

def _refuse_action(what: str, impact: Dict[str, Any], code: str, wrong: bool) -> None:
    lead = ("confirm_impact doesn't match the impact now (it changed, or the code is wrong). " if wrong else "")
    raise UniFiGuardError(
        f"{lead}Not done. {what} Show the user this impact, and if they agree call again with the same arguments "
        f"plus confirm_impact={code!r}. Impact: {json.dumps(impact, default=str)}",
        code, "confirm_impact", f"{what} Go ahead? Impact: {json.dumps(impact, default=str)}")

def _topology(site_id: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Adopted devices by id, each with its uplink device id ('uplink', None for the gateway)."""
    try:
        devices = gen.list_adopted_devices(site_id=site_id, all_pages=True)["data"]
        out = {}
        for d in devices:
            detail = gen.get_adopted_device_details(device_id=d["id"], site_id=site_id)
            out[d["id"]] = {"id": d["id"], "name": d.get("name"), "model": d.get("model"), "state": d.get("state"),
                            "uplink": (detail.get("uplink") or {}).get("deviceId"),
                            "ports": (detail.get("interfaces") or {}).get("ports") or []}
        return out
    except UniFiHTTPError as e:
        raise UniFiGuardError(
            f"Not done. The server couldn't read the device topology to check what this would take down ({e}). "
            "Try again, or do it from the UniFi app.") from None

def _behind(topo: Dict[str, Dict[str, Any]], device_id: str) -> list:
    """Every adopted device whose path to the gateway passes through device_id."""
    children: Dict[Optional[str], list] = {}
    for d in topo.values():
        children.setdefault(d["uplink"], []).append(d["id"])
    found, todo = [], list(children.get(device_id, []))
    while todo:
        i = todo.pop()
        if i in found or i == device_id:
            continue
        found.append(i)
        todo.extend(children.get(i, []))
    return sorted(found)

def _brief(topo: Dict[str, Dict[str, Any]], ids: list) -> list:
    return [{k: topo[i][k] for k in ("id", "name", "model")} for i in ids]

def _clients_through(device_ids: set, site_id: Optional[str]) -> Optional[int]:
    try:
        clients = gen.list_connected_clients(site_id=site_id, all_pages=True)["data"]
    except UniFiHTTPError:
        return None
    return sum(c.get("uplinkDeviceId") in device_ids for c in clients)

def restart_impact(device_id: str, site_id: Optional[str]) -> Dict[str, Any]:
    topo = _topology(site_id)
    if device_id not in topo:
        return {}  # not an adopted device here: let the console answer 404
    gateway = topo[device_id]["uplink"] is None
    behind = _behind(topo, device_id)
    return {"device": _brief(topo, [device_id])[0], "is_gateway": gateway, "devices_behind_it": _brief(topo, behind)}

def execute_adopted_device_action(
    device_id: Annotated[str, Field(description="Device ID; from list_adopted_devices.")],
    body: Annotated[Dict[str, Any], Field(description="JSON request body, e.g. {\"action\": \"RESTART\"}.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
    confirm_impact: Annotated[Optional[str], Field(description=IMPACT_HELP)] = None,
) -> Any:
    """Execute Adopted Device Action.
    {"action": "RESTART"} restarts a device. For the gateway or a device others uplink through, the first call only
    returns what would go offline and a confirm_impact code.
    POST /v1/sites/{siteId}/devices/{deviceId}/actions
    """
    if (body or {}).get("action") == "RESTART":
        impact = restart_impact(device_id, site_id)
        if impact and (impact["is_gateway"] or impact["devices_behind_it"]):
            code = _code(impact)
            if confirm_impact != code:
                ids = {device_id} | {d["id"] for d in impact["devices_behind_it"]}
                shown = dict(impact, clients_connected_through_them=_clients_through(ids, site_id))
                what = (f"Restarting {impact['device']['name']!r} takes down "
                        + ("the gateway: the whole site loses internet, and this server loses its connection to the "
                           "console (the cloud connector runs through it) until it's back, usually a few minutes. "
                           if impact["is_gateway"] else "")
                        + (f"{len(impact['devices_behind_it'])} devices that reach the network through it, and their clients."
                           if impact["devices_behind_it"] else ""))
                _refuse_action(what, shown, code, wrong=confirm_impact is not None)
    return gen.execute_adopted_device_action(device_id=device_id, body=body, site_id=site_id)

def port_impact(device_id: str, port_idx: int, site_id: Optional[str]) -> Dict[str, Any]:
    topo = _topology(site_id)
    if device_id not in topo:
        return {}
    port = next((p for p in topo[device_id]["ports"] if p.get("idx") == port_idx), None)
    poe = (port or {}).get("poe") or {}
    if not port or poe.get("state") != "UP":
        return {}  # nothing powered on this port: nothing to cut
    # The API doesn't say which device is on which port. Any adopted device uplinking through this switch could be
    # the one this port powers, so all of them (and what's behind them) are candidates.
    direct = sorted(i for i, d in topo.items() if d["uplink"] == device_id)
    candidates = [dict(c, devices_behind_it=_brief(topo, _behind(topo, c["id"]))) for c in _brief(topo, direct)]
    return {"switch": _brief(topo, [device_id])[0], "port": {"idx": port_idx, "poe": poe},
            "could_be_powering": candidates} if candidates else {}

def execute_port_action(
    port_idx: Annotated[int, Field(description="portIdx (int32)")],
    device_id: Annotated[str, Field(description="Device ID; from list_adopted_devices.")],
    body: Annotated[Dict[str, Any], Field(description="JSON request body, e.g. {\"action\": \"POWER_CYCLE\"}.")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty = default site.")] = None,
    confirm_impact: Annotated[Optional[str], Field(description=IMPACT_HELP)] = None,
) -> Any:
    """Execute Port Action.
    {"action": "POWER_CYCLE"} cuts PoE power briefly. On a powered port of a switch others uplink through, the first
    call only returns the devices it could be powering and a confirm_impact code.
    POST /v1/sites/{siteId}/devices/{deviceId}/interfaces/ports/{portIdx}/actions
    """
    if (body or {}).get("action") == "POWER_CYCLE":
        impact = port_impact(device_id, port_idx, site_id)
        if impact:
            code = _code(impact)
            if confirm_impact != code:
                _refuse_action(
                    f"Port {port_idx} on {impact['switch']['name']!r} is powering a device, and the API doesn't say "
                    f"which one. It could be one of {len(impact['could_be_powering'])} adopted devices that uplink "
                    "through this switch; if it is, that device and everything behind it goes offline. Check the "
                    "port in the UniFi app if unsure.", impact, code, wrong=confirm_impact is not None)
    return gen.execute_port_action(port_idx=port_idx, device_id=device_id, body=body, site_id=site_id)

# Generated tool name -> wrapper registered in its place
GUARDED = {"delete_network": delete_network, "delete_wifi_broadcast": delete_wifi_broadcast,
           "execute_adopted_device_action": execute_adopted_device_action, "execute_port_action": execute_port_action}
