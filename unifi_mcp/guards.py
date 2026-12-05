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
    """Raised (so the MCP client sees an error, not a success) when force needs confirming."""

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
        f"confirm_force={code!r}. Impact: {json.dumps(impact, default=str)}")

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
    network_id: Annotated[str, Field(description="networkId (uuid)")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty for the default site.")] = None,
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
    wifi_broadcast_id: Annotated[str, Field(description="wifiBroadcastId (uuid)")],
    site_id: Annotated[Optional[str], Field(description="Site ID; empty for the default site.")] = None,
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

# Generated tool name -> wrapper registered in its place
GUARDED = {"delete_network": delete_network, "delete_wifi_broadcast": delete_wifi_broadcast}
