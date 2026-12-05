# unifi_mcp/audit.py
# audit_network: a read-only security review of one site, built from what the Network API returns.
# Checks run in the order the live-console review (roadmap step 6) found most useful: segmentation first, then
# Wi-Fi security, rogue-DHCP guarding, firewall policies and mDNS. Everything the API can't show is listed under
# not_checked, so the AI doesn't present a partial audit as a complete one.

from typing import Any, Callable, Dict, List, Optional

from unifi_mcp import client as uc
from unifi_mcp import tools as t
from unifi_mcp.redact import redact

SEVERITY = ("high", "medium", "low", "info")
CATCH_ALL_INDEX = 2147483647  # the system policy that sets a zone pair's default action
NO_NETWORK_ZONES = {"External", "Gateway", "Vpn"}  # system zones whose traffic isn't a local network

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

    def add(self, severity: str, check: str, subject: str, finding: str, fix: str) -> None:
        self.findings.append({"severity": severity, "check": check, "subject": subject, "finding": finding, "fix": fix})

    def fetch(self, what: str, call: Callable[[], Any]) -> Any:
        """call(), or None with a not_checked entry if the console refused or failed."""
        try:
            return call()
        except uc.UniFiHTTPError as e:
            self.not_checked.append(f"{what}: the console returned an error ({str(e)[:160]})")
            return None

    def items(self, what: str, fn: Callable[..., Any]) -> Optional[List[Dict[str, Any]]]:
        page = self.fetch(what, lambda: fn(site_id=self.site_id, all_pages=True))
        if page is None:
            return None
        if page.get("truncated"):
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


def audit(site_id: Optional[str] = None) -> Dict[str, Any]:
    a = _Audit(site_id)
    nets_list = a.items("networks", t.list_networks)
    zones = a.items("firewall zones", t.list_firewall_zones)
    policies = a.items("firewall policies", t.list_firewall_policies)
    wifi_list = a.items("Wi-Fi broadcasts", t.list_wifi_broadcasts)

    nets = []
    for n in nets_list or []:
        detail = a.fetch(f"network {n.get('name')}", lambda n=n: t.get_network_details(network_id=n["id"], site_id=site_id))
        nets.append(detail or n)
    net_by_id = {n["id"]: n for n in nets}
    zone_by_id = {z["id"]: z for z in zones or []}
    zone_of_net = {nid: z for z in zones or [] for nid in z.get("networkIds", [])}
    for n in nets:  # the network's own zoneId is authoritative when the zone list doesn't mention it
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
                a.add("medium", "segmentation", f"zone {z['name']}",
                      f"has no networks, so its {len(uses)} user-defined policies ({_names(uses)}) match nothing.",
                      "Move the intended networks into this zone, or delete the policies.")
            else:
                unused.append(z)
        if unused:
            a.add("low", "segmentation", _names(unused),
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
                a.add("medium", "segmentation", f"zone {zname}",
                      f"{len(members)} networks share this zone and traffic between them is allowed by default. "
                      f"Not isolated: {_names(open_nets)}. {len(blocks)} user-defined block policies narrow that.",
                      "Put networks that shouldn't talk freely in their own zones (default between zones is block), "
                      "or check that the block policies cover every pair that matters.")
    for n in nets:
        if n.get("internetAccessEnabled") is False:
            a.add("info", "segmentation", f"network {n.get('name')}", "has internet access turned off.",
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
        if kind == "OPEN":
            if mac.get("action") == "ALLOW":
                a.add("high", "wifi", name, f"is open (no encryption) and relies on a MAC allowlist of "
                      f"{len(mac.get('macAddressFilter') or [])} addresses. MAC addresses are easy to copy, and open "
                      "Wi-Fi traffic can be read by anyone nearby.",
                      "Use WPA2/WPA3 or WPA3 personal; for devices that can't, a separate WPA2 network with its own passphrase.")
            else:
                net = net_by_id.get((w.get("network") or {}).get("networkId"), {})
                hotspot = (zone_of_net.get(net.get("id")) or {}).get("name") == "Hotspot"
                a.add("medium" if hotspot else "high", "wifi", name,
                      "is open (no encryption)" + (" on a Hotspot network" if hotspot else "") + ".",
                      "Fine for a guest portal if clients are isolated; otherwise use WPA2/WPA3 or WPA3.")
        elif kind in ("WPA2_PERSONAL", "WPA2_ENTERPRISE"):
            a.add("medium", "wifi", name, f"uses {kind} only, with no WPA3.",
                  "Switch to the WPA2/WPA3 transition mode unless a device here can't join it.")
        elif kind in ("WPA2_WPA3_PERSONAL", "WPA2_WPA3_ENTERPRISE") and sec.get("pmfMode") == "DISABLED":
            a.add("medium", "wifi", name, "has protected management frames turned off.", "Set PMF to optional or required.")
        elif kind in ("WPA2_WPA3_PERSONAL", "WPA2_WPA3_ENTERPRISE") and sec.get("pmfMode") == "OPTIONAL":
            a.add("info", "wifi", name, "is in WPA2/WPA3 transition mode with PMF optional, which older clients need.",
                  "Move to WPA3 with PMF required once every client supports it.")
        if kind and kind != "OPEN" and "groupRekeyIntervalSeconds" not in sec:
            rekey_missing += 1
        net = net_by_id.get((w.get("network") or {}).get("networkId"), {})
        zname = (zone_of_net.get(net.get("id")) or {}).get("name")
        if not w.get("clientIsolationEnabled") and (net.get("isolationEnabled") or zname == "Hotspot"):
            a.add("medium", "wifi", name, f"carries {'Hotspot' if zname == 'Hotspot' else 'isolated'} network "
                  f"{net.get('name')}, but clients on it can still reach each other.",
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
        a.add("medium", "dhcp", _names(unguarded),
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
                a.add("medium", "firewall", f"policy {p.get('name')}",
                      f"allows {src} -> {dst} by MAC address ({macs} addresses). Any device that copies one of those "
                      "MACs gets the same access." + ("" if p.get("loggingEnabled") else " Logging is off."),
                      "Match by IP with DHCP reservations, or by network, and turn on logging.")
        unlogged = [p for p in user if p.get("enabled") and p["action"]["type"] in ("BLOCK", "REJECT") and not p.get("loggingEnabled")]
        if unlogged:
            a.add("low", "firewall", _names(unlogged), f"{len(unlogged)} user-defined block policies don't log.",
                  "Turn on logging so blocked attempts show up.")
        disabled = [p for p in user if not p.get("enabled")]
        if disabled:
            a.add("info", "firewall", _names(disabled), f"{len(disabled)} user-defined policies are turned off.",
                  "Delete them if they're no longer needed.")

    # 5. mDNS
    for n in nets:
        if n.get("isolationEnabled") and n.get("mdnsForwardingEnabled"):
            a.add("low", "mdns", f"network {n.get('name')}",
                  "is isolated but forwards mDNS, so its devices are still discoverable from other networks.",
                  "Fine for printers or casting; otherwise turn off mDNS forwarding.")

    a.findings.sort(key=lambda f: SEVERITY.index(f["severity"]))
    return {
        "site_id": site_id or uc.default_site_id(),
        "counts": {s: sum(f["severity"] == s for f in a.findings) for s in SEVERITY},
        "checked": {"networks": len(nets), "zones": len(zones or []), "firewall_policies": len(policies or []),
                    "wifi_broadcasts": len(wifi)},
        "segmentation": segmentation,
        "zone_defaults": defaults,
        "findings": a.findings,
        "not_checked": a.not_checked + [f"{x}: not in the Network API" for x in NOT_IN_API],
    }
