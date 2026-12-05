# unifi_mcp/audit.py
# audit_network: a read-only security review of one site, built from what the Network API returns.
# Every check belongs to one of three tiers, each a security target that includes the ones before it:
#   essentials  - the minimum for any network
#   recommended - segmentation and Wi-Fi settings most networks should have
#   hardened    - default-deny and the strictest Wi-Fi, for networks that can take it
# A review against a tier reports the gaps up to that tier and the highest tier the site already meets.
# The setup planner (roadmap step 10) will close the same gaps, so the tiers live here, in one place.
# Everything the API can't show is listed under not_checked, so a partial audit isn't presented as complete.

import re
from typing import Any, Callable, Dict, List, Optional

from unifi_mcp import client as uc
from unifi_mcp import tools as t
from unifi_mcp.redact import redact

TIERS = ("essentials", "recommended", "hardened")
SEVERITY = ("high", "medium", "low", "info")
CATCH_ALL_INDEX = 2147483647  # the system policy that sets a zone pair's default action
NO_NETWORK_ZONES = {"External", "Gateway", "Vpn"}  # system zones whose traffic isn't a local network
CAMERA_NAME = re.compile(r"cam|camera|security|nvr|protect|cctv|surveil", re.I)

# Settings the API has no field or endpoint for (see docs/troubleshooting.md, "What the API can't reach")
NOT_IN_API = [
    "IDS/IPS (threat management) and its blocking mode",
    "port forwarding and UPnP on the gateway",
    "the management VLAN, and which network devices are managed from",
    "switch hardening: STP port modes, BPDU guard, loop protection, port VLANs",
    "admins, their roles and MFA on the UniFi account",
    "backups",
]


class _Audit:
    def __init__(self, site_id: Optional[str]):
        self.site_id = site_id
        self.findings: List[Dict[str, Any]] = []
        self.not_checked: List[str] = []
        self.failed = False

    def add(self, tier: Optional[str], severity: str, check: str, subject: str, finding: str, fix: str) -> None:
        """tier: the lowest tier that requires fixing this; None for notes that no tier requires."""
        self.findings.append({"tier": tier, "severity": severity, "check": check, "subject": subject,
                              "finding": finding, "fix": fix})

    def fetch(self, what: str, call: Callable[[], Any]) -> Any:
        """call(), or None with a not_checked entry if the console refused or failed."""
        try:
            return call()
        except uc.UniFiHTTPError as e:
            self.failed = True
            self.not_checked.append(f"{what}: the console returned an error ({str(e)[:160]})")
            return None

    def items(self, what: str, fn: Callable[..., Any]) -> Optional[List[Dict[str, Any]]]:
        page = self.fetch(what, lambda: fn(site_id=self.site_id, all_pages=True))
        if page is None:
            return None
        if page.get("truncated"):
            self.failed = True
            self.not_checked.append(f"{what}: only the first {len(page['data'])} were checked (UNIFI_MAX_ITEMS)")
        return page.get("data", [])


def _names(items: List[Dict[str, Any]]) -> str:
    return ", ".join(sorted(str(i.get("name", i.get("id"))) for i in items))


def _filter_types(policy: Dict[str, Any]) -> List[str]:
    return [((policy.get(side) or {}).get("trafficFilter") or {}).get("type") for side in ("source", "destination")]


def _default_action(policies: List[Dict[str, Any]]) -> Optional[str]:
    """The action of a zone pair's catch-all: the enabled policy with no filters that applies to new connections."""
    catch = [p for p in policies if p.get("enabled") and not any(_filter_types(p))
             and "protocolFilter" not in (p.get("ipProtocolScope") or {}) and not p.get("connectionStateFilter")]
    if not catch:
        return None
    return max(catch, key=lambda p: p.get("index", 0))["action"]["type"]


def audit(site_id: Optional[str] = None, tier: str = "recommended") -> Dict[str, Any]:
    if tier not in TIERS:
        raise uc.UniFiConfigError(f"tier must be one of {', '.join(TIERS)}, not {tier!r}")
    a = _Audit(site_id)
    nets_list = a.items("networks", t.list_networks)
    zones = a.items("firewall zones", t.list_firewall_zones)
    policies = a.items("firewall policies", t.list_firewall_policies)
    wifi_list = a.items("Wi-Fi broadcasts", t.list_wifi_broadcasts)
    devices = a.items("devices", t.list_adopted_devices)

    nets = []
    for n in nets_list or []:
        detail = a.fetch(f"network {n.get('name')}", lambda n=n: t.get_network_details(network_id=n["id"], site_id=site_id))
        nets.append(detail or n)
    net_by_id = {n["id"]: n for n in nets}
    zone_by_id = {z["id"]: z for z in zones or []}
    zone_of_net = {nid: z for z in zones or [] for nid in z.get("networkIds", [])}
    for n in nets:  # the network's own zoneId counts when the zone list doesn't mention it
        if n.get("zoneId") in zone_by_id:
            zone_of_net.setdefault(n["id"], zone_by_id[n["zoneId"]])

    # 1. Segmentation
    segmentation: Dict[str, List[str]] = {}
    defaults: Dict[str, str] = {}
    if zones is not None and policies is not None:
        user = [p for p in policies if (p.get("metadata") or {}).get("origin") == "USER_DEFINED"]
        lan_zones = [z for z in zones if z.get("name") not in NO_NETWORK_ZONES]
        for z in lan_zones:
            members = [net_by_id[i] for i in z.get("networkIds", []) if i in net_by_id]
            if members:
                segmentation[z["name"]] = sorted(m.get("name", m["id"]) for m in members)
        for src in lan_zones:
            for dst in lan_zones:
                if src["name"] in segmentation and dst["name"] in segmentation:
                    pair = [p for p in policies if p["source"].get("zoneId") == src["id"] and p["destination"].get("zoneId") == dst["id"]]
                    action = _default_action(pair)
                    if action:
                        defaults[f"{src['name']} -> {dst['name']}"] = action
        unused = []
        for z in lan_zones:
            if (z.get("metadata") or {}).get("origin") != "USER_DEFINED" or z.get("networkIds"):
                continue
            uses = [p for p in user if z["id"] in (p["source"].get("zoneId"), p["destination"].get("zoneId"))]
            if uses:
                a.add("recommended", "medium", "segmentation", f"zone {z['name']}",
                      f"has no networks, so its {len(uses)} user-defined policies ({_names(uses)}) match nothing.",
                      "Move the intended networks into this zone, or delete the policies.")
            else:
                unused.append(z)
        if unused:
            a.add("recommended", "low", "segmentation", _names(unused),
                  f"{len(unused)} custom zones have no networks and no policies, so they separate nothing. "
                  "Their system defaults would block traffic to other zones if networks were moved in.",
                  "Move the networks they were made for into them (check what each network needs to reach first), or delete them.")
        for zname, members in segmentation.items():
            if len(members) < 2 or defaults.get(f"{zname} -> {zname}") != "ALLOW":
                continue
            z = next(z for z in zones if z["name"] == zname)
            open_nets = [net_by_id[i] for i in z["networkIds"] if i in net_by_id and not net_by_id[i].get("isolationEnabled")]
            if len(open_nets) >= 2:
                blocks = [p for p in user if p.get("enabled") and p["action"]["type"] == "BLOCK"
                          and p["source"].get("zoneId") == z["id"] and p["destination"].get("zoneId") == z["id"]]
                a.add("recommended", "medium", "segmentation", f"zone {zname}",
                      f"{len(members)} networks share this zone and traffic between them is allowed by default. "
                      f"Not isolated: {_names(open_nets)}. {len(blocks)} user-defined block policies narrow that.",
                      "Put networks that shouldn't talk freely in their own zones (default between zones is block), "
                      "or check that the block policies cover every pair that matters.")
        allowed = sorted(p for p, act in defaults.items() if act == "ALLOW" and p.split(" -> ")[0] != p.split(" -> ")[1])
        if allowed:
            a.add("hardened", "low", "segmentation", ", ".join(allowed),
                  f"{len(allowed)} pairs of zones with networks allow traffic by default.",
                  "Hardened networks block between zones by default and allow only what's needed, with explicit policies.")
    for n in nets:
        if n.get("internetAccessEnabled") and CAMERA_NAME.search(str(n.get("name", ""))):
            a.add("hardened", "low", "segmentation", f"network {n.get('name')}",
                  "looks like a camera or security network (by its name) and has internet access.",
                  "Turn off internet access if the devices only need to reach a local recorder (UniFi Protect works locally).")
        if n.get("internetAccessEnabled") is False:
            a.add(None, "info", "segmentation", f"network {n.get('name')}", "has internet access turned off.",
                  "Nothing to do if intended.")

    # 2. Wi-Fi security
    wifi = []
    for w in wifi_list or []:
        detail = a.fetch(f"Wi-Fi {w.get('name')}", lambda w=w: t.get_wifi_broadcast_details(wifi_broadcast_id=w["id"], site_id=site_id))
        wifi.append(redact(detail or w))
    rekey_missing = 0
    for w in wifi:
        if not w.get("enabled", True):
            continue
        name = f"Wi-Fi {w.get('name')}"
        sec = w.get("securityConfiguration") or {}
        kind = sec.get("type")
        mac = w.get("clientFilteringPolicy") or {}
        net = net_by_id.get((w.get("network") or {}).get("networkId"), {})
        zname = (zone_of_net.get(net.get("id")) or {}).get("name")
        if kind == "OPEN":
            if mac.get("action") == "ALLOW":
                a.add("essentials", "high", "wifi", name, f"is open (no encryption) and relies on a MAC allowlist of "
                      f"{len(mac.get('macAddressFilter') or [])} addresses. MAC addresses are easy to copy, and open "
                      "Wi-Fi traffic can be read by anyone nearby.",
                      "Use WPA2/WPA3 or WPA3 personal; for devices that can't, a separate WPA2 network with its own passphrase.")
            elif zname == "Hotspot" and w.get("clientIsolationEnabled"):
                a.add("hardened", "low", "wifi", name, "is an open guest network (Hotspot, clients isolated).",
                      "Fine for a captive portal. Hardened: an encrypted guest network (WPA2/WPA3 with a shared passphrase).")
            else:
                a.add("essentials", "high" if zname != "Hotspot" else "medium", "wifi", name,
                      "is open (no encryption)" + (" on a Hotspot network without client isolation" if zname == "Hotspot" else "") + ".",
                      "Use WPA2/WPA3 or WPA3; open Wi-Fi is only for a guest portal with client isolation.")
        elif kind in ("WPA2_PERSONAL", "WPA2_ENTERPRISE"):
            a.add("recommended", "medium", "wifi", name, f"uses {kind} only, with no WPA3.",
                  "Switch to the WPA2/WPA3 transition mode unless a device here can't join it.")
        elif kind in ("WPA2_WPA3_PERSONAL", "WPA2_WPA3_ENTERPRISE"):
            if sec.get("pmfMode") == "DISABLED":
                a.add("recommended", "medium", "wifi", name, "has protected management frames turned off.",
                      "Set PMF to optional or required.")
            a.add("hardened", "low", "wifi", name,
                  f"is in WPA2/WPA3 transition mode{' with PMF optional' if sec.get('pmfMode') == 'OPTIONAL' else ''}, "
                  "which older clients need but which lets them connect with WPA2.",
                  "Move to WPA3 with PMF required once every client supports it.")
        elif kind in ("WPA3_PERSONAL", "WPA3_ENTERPRISE") and sec.get("pmfMode") not in (None, "REQUIRED"):
            a.add("hardened", "low", "wifi", name, f"uses WPA3 with PMF {sec.get('pmfMode', '').lower()}.", "Set PMF to required.")
        if kind and kind != "OPEN" and "groupRekeyIntervalSeconds" not in sec:
            rekey_missing += 1
        if not w.get("clientIsolationEnabled") and net.get("isolationEnabled") and zname != "Hotspot":
            a.add("recommended", "medium", "wifi", name,
                  f"carries isolated network {net.get('name')}, but clients on it can still reach each other.",
                  "Turn on client isolation for this broadcast, unless its devices need to talk to each other.")
    if rekey_missing:
        a.not_checked.append(f"Wi-Fi group rekey interval: the console didn't return it for {rekey_missing} encrypted broadcasts")
    no_proxy = [w for w in wifi if w.get("enabled", True) and "mdnsProxyConfiguration" not in w]
    if no_proxy:
        a.not_checked.append(f"Wi-Fi mDNS proxy mode: not returned for {_names(no_proxy)}")

    # 3. Rogue DHCP
    served = [n for n in nets if ((n.get("ipv4Configuration") or {}).get("dhcpConfiguration") or {}).get("mode") == "SERVER"]
    unguarded = [n for n in served if not (n.get("dhcpGuarding") or {}).get("trustedDhcpServerIpAddresses")]
    if unguarded:
        a.add("essentials", "medium", "dhcp", _names(unguarded),
              f"{len(unguarded)} of {len(served)} networks the gateway serves DHCP on {'has' if len(unguarded) == 1 else 'have'} no DHCP guarding, "
              "so a rogue DHCP server there can hand out its own gateway and DNS.",
              "Turn on DHCP guarding with the gateway's address as the trusted server.")

    # 4. Firewall
    if policies is not None:
        user = [p for p in policies if (p.get("metadata") or {}).get("origin") == "USER_DEFINED"]
        for p in user:
            if p.get("enabled") and p["action"]["type"] == "ALLOW" and "MAC_ADDRESS" in _filter_types(p):
                macs = sum(len(((p.get(s) or {}).get("trafficFilter") or {}).get("macAddressFilter", {}).get("macAddresses", []))
                           for s in ("source", "destination"))
                src = zone_by_id.get(p["source"].get("zoneId"), {}).get("name")
                dst = zone_by_id.get(p["destination"].get("zoneId"), {}).get("name")
                a.add("hardened", "medium", "firewall", f"policy {p.get('name')}",
                      f"allows {src} -> {dst} by MAC address ({macs} addresses). Any device that copies one of those "
                      "MACs gets the same access." + ("" if p.get("loggingEnabled") else " Logging is off."),
                      "Match by IP with DHCP reservations, or by network, and turn on logging.")
        unlogged = [p for p in user if p.get("enabled") and p["action"]["type"] in ("BLOCK", "REJECT") and not p.get("loggingEnabled")]
        if unlogged:
            a.add("recommended", "low", "firewall", _names(unlogged), f"{len(unlogged)} user-defined block policies don't log.",
                  "Turn on logging so blocked attempts show up.")
        disabled = [p for p in user if not p.get("enabled")]
        if disabled:
            a.add(None, "info", "firewall", _names(disabled), f"{len(disabled)} user-defined policies are turned off.",
                  "Delete them if they're no longer needed.")

    # 5. mDNS
    for n in nets:
        if n.get("isolationEnabled") and n.get("mdnsForwardingEnabled"):
            a.add("recommended", "low", "mdns", f"network {n.get('name')}",
                  "is isolated but forwards mDNS, so its devices are still discoverable from other networks.",
                  "Fine for printers or casting; otherwise turn off mDNS forwarding.")

    # 6. Firmware
    waiting = [d for d in devices or [] if d.get("firmwareUpdatable")]
    if waiting:
        a.add("essentials", "medium", "firmware", _names(waiting),
              f"{len(waiting)} devices have a firmware update waiting.",
              "Update them in the UniFi app (the API can't start an upgrade), ideally at a quiet time.")

    rank = {name: i for i, name in enumerate(TIERS)}
    gaps = {name: sum(f["tier"] == name for f in a.findings) for name in TIERS}
    meets = "none"
    for name in TIERS:
        if gaps[name]:
            break
        meets = name
    shown = [f for f in a.findings if f["tier"] is None or rank[f["tier"]] <= rank[tier]]
    shown.sort(key=lambda f: (rank.get(f["tier"], len(TIERS)), SEVERITY.index(f["severity"])))
    return {
        "site_id": site_id or uc.default_site_id(),
        "tier": tier,
        "meets": meets,
        "meets_note": ("Some reads failed or were cut short (see not_checked), so this site may not fully meet "
                       f"{meets!r}." if a.failed and meets != "none" else None),
        "gaps": gaps,
        "checked": {"networks": len(nets), "zones": len(zones or []), "firewall_policies": len(policies or []),
                    "wifi_broadcasts": len(wifi), "devices": len(devices or [])},
        "segmentation": segmentation,
        "zone_defaults": defaults,
        "findings": shown,
        "not_checked": a.not_checked + [f"{x}: not in the Network API" for x in NOT_IN_API],
    }
