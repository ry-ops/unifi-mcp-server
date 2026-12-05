# unifi_mcp/setup_plan.py
# plan_network_setup: turns a tiered review into a plan. Read-only: it builds the plan and changes nothing.
#
# The plan only ever CREATES (decided December 5, 2026). It adds new, compliant segments next to the existing network
# (a Guest network for Essentials, an IoT zone for Recommended, a Cameras zone for Hardened) and never moves an
# existing network between zones, never edits or deletes anything, and never touches the WAN or the network the
# console and access points use. Existing devices keep connecting exactly as before; people move devices to the new
# segments when they're ready. Every other gap the review found is listed under manual, with the tool that would make
# the change and why it isn't automatic. apply_network_setup (roadmap step 11) runs a plan only with its plan_code.
#
# Steps refer to objects created by earlier steps as "$ref:<ref>.id". Wi-Fi passphrases are "[GENERATED ON APPLY]":
# the apply step makes a random one and never returns it, so it never reaches the AI.

import hashlib, ipaddress, json, re
from typing import Any, Dict, List, Optional

from unifi_mcp import client as uc
from unifi_mcp import tools as t
from unifi_mcp.audit import CAMERA_NAME, TIERS, audit, parse_exceptions

GENERATED = "[GENERATED ON APPLY]"
GUEST_NAME = re.compile(r"guest|hotspot|visitor", re.I)
IOT_NAME = re.compile(r"\biot\b|smart|things|devices", re.I)
NOT_POSSIBLE = [
    "Wired devices: the API can't set a switch port's VLAN or port profile, so plug-in devices move to a new segment "
    "only when you change their port in the UniFi app.",
    "DHCP reservations (fixed IPs), IDS/IPS and the management VLAN aren't in the Network API.",
]

# Why a gap needs a person: which tool would change it, and what makes it more than a create.
MANUAL = {
    "wifi.open": ("update_wifi_broadcast", "changes how existing devices join this Wi-Fi"),
    "wifi.wpa2-only": ("update_wifi_broadcast", "older devices may not rejoin after the change"),
    "wifi.pmf-off": ("update_wifi_broadcast", "older devices may not rejoin after the change"),
    "wifi.transition-mode": ("update_wifi_broadcast", "WPA2-only devices can't rejoin"),
    "wifi.pmf-not-required": ("update_wifi_broadcast", "older devices may not rejoin after the change"),
    "wifi.client-isolation": ("update_wifi_broadcast", "devices on it stop reaching each other"),
    "dhcp.unguarded": ("update_network", "edits an existing network"),
    "mdns.isolated-forwarding": ("update_network", "devices elsewhere stop discovering these"),
    "network.camera-internet": ("update_network", "cuts internet for existing devices"),
    "zone.shared-allow": ("update_firewall_zone", "moving networks between zones changes what existing devices can reach"),
    "zone.unused": ("update_firewall_zone or delete_custom_firewall_zone", "moves networks or deletes a zone"),
    "zone.policies-match-nothing": ("update_firewall_zone", "moves networks into the zone"),
    "zone.default-allow": ("create_firewall_policy", "a block between existing zones changes what existing devices can reach"),
    "firewall.mac-allow": ("update_firewall_policy", "devices relying on the MAC match lose access until reservations exist"),
    "firewall.block-unlogged": ("patch_firewall_policy", "edits existing policies"),
    "firmware.update-waiting": ("the UniFi app", "the API can't start a firmware upgrade"),
}


def _wifi(name: str, network_ref: str, isolate: bool, tier: str) -> Dict[str, Any]:
    if tier == "hardened":
        security = {"type": "WPA3_PERSONAL", "passphrase": GENERATED, "fastRoamingEnabled": False,
                    "saeConfiguration": {"anticloggingThresholdSeconds": 5, "syncTimeSeconds": 5}}
    else:
        security = {"type": "WPA2_WPA3_PERSONAL", "passphrase": GENERATED, "pmfMode": "OPTIONAL", "fastRoamingEnabled": False,
                    "wpa3FastRoamingEnabled": False, "saeConfiguration": {"anticloggingThresholdSeconds": 5, "syncTimeSeconds": 5}}
    return {"type": "STANDARD", "name": name, "enabled": False, "network": {"type": "SPECIFIC", "networkId": f"$ref:{network_ref}.id"},
            "securityConfiguration": security, "broadcastingFrequenciesGHz": [2.4, 5], "bandSteeringEnabled": True,
            "clientIsolationEnabled": isolate, "hideName": False, "advertiseDeviceName": False, "arpProxyEnabled": False,
            "bssTransitionEnabled": True, "channel2gLockedTo6": False, "dtimPeriod2gLockedTo3": False,
            "multicastToUnicastConversionEnabled": False, "uapsdEnabled": False}


def _network(name: str, vlan: int, subnet: ipaddress.IPv4Network, zone: str, internet: bool) -> Dict[str, Any]:
    gw = str(subnet.network_address + 1)
    return {"management": "GATEWAY", "name": name, "enabled": True, "vlanId": vlan, "zoneId": zone,
            "isolationEnabled": True, "internetAccessEnabled": internet, "mdnsForwardingEnabled": False,
            "cellularBackupEnabled": False, "dhcpGuarding": {"trustedDhcpServerIpAddresses": [gw]},
            "ipv4Configuration": {"autoScaleEnabled": False, "hostIpAddress": gw, "prefixLength": subnet.prefixlen,
                                  "dhcpConfiguration": {"mode": "SERVER", "leaseTimeSeconds": 86400, "pingConflictDetectionEnabled": True,
                                                        "ipAddressRange": {"start": str(subnet.network_address + 6),
                                                                           "stop": str(subnet.broadcast_address - 1)}}}}


def _subnets(nets: List[Dict[str, Any]]) -> List[ipaddress.IPv4Network]:
    out = []
    for n in nets:
        v4 = n.get("ipv4Configuration") or {}
        try:
            out.append(ipaddress.ip_network(f"{v4['hostIpAddress']}/{v4['prefixLength']}", strict=False))
        except (KeyError, ValueError):
            pass
    return out


def plan_code(steps: List[Dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()[:12]


def plan(site_id: Optional[str] = None, tier: str = "recommended", exceptions: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if exceptions is None:
        import os
        exceptions = parse_exceptions(os.getenv("UNIFI_AUDIT_ACCEPT", ""))
    review = audit(site_id, tier, exceptions)
    nets = [t.get_network_details(network_id=n["id"], site_id=site_id) for n in t.list_networks(site_id=site_id, all_pages=True)["data"]]
    zones = t.list_firewall_zones(site_id=site_id, all_pages=True)["data"]
    ssids = {w.get("name") for w in t.list_wifi_broadcasts(site_id=site_id, all_pages=True)["data"]}
    zone_by_id = {z["id"]: z for z in zones}
    zone_names = {z.get("name") for z in zones}
    by_name = {z.get("name"): z for z in zones}
    used_vlans = {n.get("vlanId") for n in nets}
    taken = _subnets(nets)

    def free_vlan(preferred: int) -> int:
        vlan = preferred
        while vlan in used_vlans:
            vlan += 1
        used_vlans.add(vlan)
        return vlan

    def free_subnet(vlan: int) -> ipaddress.IPv4Network:
        for cand in [f"192.168.{vlan % 256}.0/24", f"10.{vlan % 256}.0.0/24"] + [f"10.{vlan % 256}.{i}.0/24" for i in range(1, 256)]:
            net = ipaddress.ip_network(cand)
            if not any(net.overlaps(x) for x in taken):
                taken.append(net)
                return net
        raise uc.UniFiConfigError("no free /24 found for a new network")

    def unique(name: str, existing: set) -> str:
        if name not in existing:
            return name
        i = 2
        while f"{name} {i}" in existing:
            i += 1
        return f"{name} {i}"

    steps: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    extra_manual: List[Dict[str, str]] = []
    rank = TIERS.index(tier)

    def add(action: str, ref: str, body: Dict[str, Any], why: str) -> None:
        steps.append({"step": len(steps) + 1, "tool": action, "ref": ref, "body": body, "why": why})

    def existing(pattern: "re.Pattern") -> Optional[Dict[str, Any]]:
        return next((n for n in nets if pattern.search(str(n.get("name", "")))), None)

    segments = [
        ("essentials", "Guest", GUEST_NAME, 50),
        ("recommended", "IoT", IOT_NAME, 30),
        ("hardened", "Cameras", CAMERA_NAME, 40),
    ]
    for seg_tier, name, pattern, vlan_pref in segments:
        if TIERS.index(seg_tier) > rank:
            continue
        accept = exceptions.get(f"setup.segment:{name}")
        if accept is not None:
            skipped.append({"segment": name, "reason": f"accepted in UNIFI_AUDIT_ACCEPT{': ' + accept if accept else ''}"})
            continue
        found = existing(pattern)
        if name == "Guest":
            in_hotspot = [n for n in nets if zone_by_id.get(n.get("zoneId"), {}).get("name") == "Hotspot"]
            found = in_hotspot[0] if in_hotspot else found
        if found:
            zone = zone_by_id.get(found.get("zoneId"), {})
            sharing = [n for n in nets if n.get("zoneId") == found.get("zoneId") and n["id"] != found["id"]]
            skipped.append({"segment": name, "reason": f"network {found.get('name')!r} already covers it"})
            wanted = "Hotspot" if name == "Guest" else None
            if (wanted and zone.get("name") != wanted) or (not wanted and sharing):
                extra_manual.append({"id": f"setup.segment:{name}", "change": f"Move network {found.get('name')!r} out of zone "
                                     f"{zone.get('name')!r} into {'the Hotspot zone' if wanted else 'a zone of its own'}.",
                                     "tool": "update_firewall_zone",
                                     "why_not_automatic": "moving an existing network changes what its devices can reach"})
            continue
        vlan = free_vlan(vlan_pref)
        subnet = free_subnet(vlan)
        ref = name.lower()
        if name == "Guest":
            hotspot = by_name.get("Hotspot")
            if not hotspot:
                skipped.append({"segment": name, "reason": "this site has no Hotspot zone"})
                continue
            zone_value = hotspot["id"]
        else:
            zname = unique(name, zone_names)
            zone_names.add(zname)
            add("create_custom_firewall_zone", f"{ref}-zone", {"name": zname, "networkIds": []},
                f"A zone of its own for {name}: traffic to and from other zones is blocked unless a policy allows it.")
            zone_value = f"$ref:{ref}-zone.id"
        net_name = unique(name, {n.get("name") for n in nets})
        add("create_network", f"{ref}-network", _network(net_name, vlan, subnet, zone_value, internet=name != "Cameras"),
            f"VLAN {vlan}, {subnet}, isolated, DHCP guarding on" + (", no internet access" if name == "Cameras" else "") + ".")
        if name == "IoT":
            internal = by_name.get("Internal")
            if internal:
                add("create_firewall_policy", "iot-allow-from-internal",
                    {"name": "Allow Internal to IoT", "enabled": True, "loggingEnabled": False,
                     "action": {"type": "ALLOW", "allowReturnTraffic": True}, "source": {"zoneId": internal["id"]},
                     "destination": {"zoneId": "$ref:iot-zone.id"}, "ipProtocolScope": {"ipVersion": "IPV4_AND_IPV6"}},
                    "Phones and computers on Internal can still reach and control IoT devices; IoT can't start "
                    "connections into Internal.")
        if name != "Cameras":
            add("create_wifi_broadcast", f"{ref}-wifi", _wifi(unique(name, ssids), f"{ref}-network", isolate=True, tier=tier),
                "Created turned off. Turn it on when you're ready to move devices; the passphrase is generated on apply "
                "and shown only in the UniFi app.")
            ssids.add(name)

    manual = extra_manual + [
        {"id": f["id"], "change": f"{f['subject']} {f['finding']} Fix: {f['fix']}",
         "tool": MANUAL.get(f["id"].split(":")[0], ("", ""))[0] or None,
         "why_not_automatic": MANUAL.get(f["id"].split(":")[0], ("", "edits an existing object"))[1]}
        for f in review["findings"] if f["tier"] is not None
    ]
    return {
        "site_id": review["site_id"],
        "tier": tier,
        "meets_now": review["meets"],
        "steps": steps,
        "plan_code": plan_code(steps) if steps else None,
        "skipped_segments": skipped,
        "manual": manual,
        "not_possible": NOT_POSSIBLE,
        "note": ("Nothing has changed. Every step only creates; existing devices keep connecting as before. To apply, "
                 "a later release adds apply_network_setup, which needs plan_code."),
    }
