# unifi_mcp/audit.py
# audit_network: a read-only security review of one site, built from what the Network API returns.
# Every check belongs to one of three tiers, each a security target that includes the ones before it:
#   essentials  - the minimum for any network
#   recommended - segmentation and Wi-Fi settings most networks should have
#   hardened    - default-deny and the strictest Wi-Fi, for networks that can take it
# A review against a tier reports the gaps up to that tier and the highest tier the site already meets.
# The setup planner (roadmap step 10) will close the same gaps, so the tiers live here, in one place.
# Everything the API can't show is listed under not_checked, so a partial audit isn't presented as complete.

import os, re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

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


def parse_exceptions(raw: str) -> Dict[str, str]:
    """UNIFI_AUDIT_ACCEPT: entries separated by ';', each a finding id with an optional '= reason'.
    An id is rule:name, as audit_network returns it; name '*' accepts the rule everywhere."""
    out: Dict[str, str] = {}
    for entry in raw.split(";"):
        fid, _, reason = entry.partition("=")
        if fid.strip():
            out[fid.strip()] = reason.strip()
    return out


class _Audit:
    def __init__(self, site_id: Optional[str], exceptions: Dict[str, str]):
        self.site_id = site_id
        self.findings: List[Dict[str, Any]] = []
        self.accepted: List[Dict[str, Any]] = []
        self.not_checked: List[str] = []
        self.failed = False
        self.exceptions = exceptions
        self.used: set = set()
        self.grouped: Dict[str, List[str]] = {}  # rule -> names a grouped finding lists, for per-item ids

    def _accepted(self, rule: str, name: str) -> Optional[str]:
        """The exception entry that accepts rule:name, if any."""
        for key in (f"{rule}:{name}", f"{rule}:*"):
            if key in self.exceptions:
                self.used.add(key)
                return key
        return None

    def add(self, tier: Optional[str], severity: str, rule: str, name: str, subject: str, finding: str, fix: str) -> None:
        """tier: the lowest tier that requires fixing this; None for notes that no tier requires.
        rule and name make the finding's id, which UNIFI_AUDIT_ACCEPT uses to accept it on purpose."""
        fid = f"{rule}:{name}"
        key = self._accepted(rule, name)
        if key:
            self.accepted.append({"id": fid, "tier": tier, "reason": self.exceptions[key] or None, "finding": f"{subject} {finding}"})
            return
        entry = {"id": fid, "tier": tier, "severity": severity, "subject": subject, "finding": finding, "fix": fix}
        if name == "*" and len(self.grouped.get(rule, [])) > 1:
            entry["ids"] = [f"{rule}:{n}" for n in self.grouped[rule]]  # accept one item, or rule:* for all
        self.findings.append(entry)

    def group(self, tier: Optional[str], rule: str, items: Iterable[Tuple[str, Any]], what: str) -> List[Any]:
        """For findings that list several things: the items not accepted. Accepted ones are recorded one by one."""
        kept = []
        for name, item in items:
            key = self._accepted(rule, name)
            if key:
                self.accepted.append({"id": f"{rule}:{name}", "tier": tier, "reason": self.exceptions[key] or None,
                                      "finding": f"{name}: {what}"})
            else:
                kept.append(item)
                self.grouped.setdefault(rule, []).append(name)
        return kept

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


def audit(site_id: Optional[str] = None, tier: str = "recommended", exceptions: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if tier not in TIERS:
        raise uc.UniFiConfigError(f"tier must be one of {', '.join(TIERS)}, not {tier!r}")
    if exceptions is None:
        exceptions = parse_exceptions(os.getenv("UNIFI_AUDIT_ACCEPT", ""))
    a = _Audit(site_id, exceptions)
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
                a.add("recommended", "medium", "zone.policies-match-nothing", z["name"], f"zone {z['name']}",
                      f"has no networks, so its {len(uses)} user-defined policies ({_names(uses)}) match nothing.",
                      "Move the intended networks into this zone, or delete the policies.")
            else:
                unused.append(z)
        unused = a.group("recommended", "zone.unused", ((z["name"], z) for z in unused), "custom zone with no networks or policies")
        if unused:
            a.add("recommended", "low", "zone.unused", "*" if len(unused) > 1 else unused[0]["name"], _names(unused),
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
                a.add("recommended", "medium", "zone.shared-allow", zname, f"zone {zname}",
                      f"{len(members)} networks share this zone and traffic between them is allowed by default. "
                      f"Not isolated: {_names(open_nets)}. {len(blocks)} user-defined block policies narrow that.",
                      "Put networks that shouldn't talk freely in their own zones (default between zones is block), "
                      "or check that the block policies cover every pair that matters.")
        allowed = sorted(p for p, act in defaults.items() if act == "ALLOW" and p.split(" -> ")[0] != p.split(" -> ")[1])
        allowed = a.group("hardened", "zone.default-allow", ((p, p) for p in allowed), "zone pair allows traffic by default")
        if allowed:
            a.add("hardened", "low", "zone.default-allow", "*" if len(allowed) > 1 else allowed[0], ", ".join(allowed),
                  f"{len(allowed)} pairs of zones with networks allow traffic by default.",
                  "Hardened networks block between zones by default and allow only what's needed, with explicit policies.")
    for n in nets:
        if n.get("internetAccessEnabled") and CAMERA_NAME.search(str(n.get("name", ""))):
            a.add("hardened", "low", "network.camera-internet", str(n.get("name")), f"network {n.get('name')}",
                  "looks like a camera or security network (by its name) and has internet access.",
                  "Turn off internet access if the devices only need to reach a local recorder (UniFi Protect works locally).")
        if n.get("internetAccessEnabled") is False:
            a.add(None, "info", "network.no-internet", str(n.get("name")), f"network {n.get('name')}", "has internet access turned off.",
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
        name, key = f"Wi-Fi {w.get('name')}", str(w.get("name"))
        sec = w.get("securityConfiguration") or {}
        kind = sec.get("type")
        mac = w.get("clientFilteringPolicy") or {}
        net = net_by_id.get((w.get("network") or {}).get("networkId"), {})
        zname = (zone_of_net.get(net.get("id")) or {}).get("name")
        if kind == "OPEN":
            if mac.get("action") == "ALLOW":
                a.add("essentials", "high", "wifi.open", key, name, f"is open (no encryption) and relies on a MAC allowlist of "
                      f"{len(mac.get('macAddressFilter') or [])} addresses. MAC addresses are easy to copy, and open "
                      "Wi-Fi traffic can be read by anyone nearby.",
                      "Use WPA2/WPA3 or WPA3 personal; for devices that can't, a separate WPA2 network with its own passphrase.")
            elif zname == "Hotspot" and w.get("clientIsolationEnabled"):
                a.add("hardened", "low", "wifi.open", key, name, "is an open guest network (Hotspot, clients isolated).",
                      "Fine for a captive portal. Hardened: an encrypted guest network (WPA2/WPA3 with a shared passphrase).")
            else:
                a.add("essentials", "high" if zname != "Hotspot" else "medium", "wifi.open", key, name,
                      "is open (no encryption)" + (" on a Hotspot network without client isolation" if zname == "Hotspot" else "") + ".",
                      "Use WPA2/WPA3 or WPA3; open Wi-Fi is only for a guest portal with client isolation.")
        elif kind in ("WPA2_PERSONAL", "WPA2_ENTERPRISE"):
            a.add("recommended", "medium", "wifi.wpa2-only", key, name, f"uses {kind} only, with no WPA3.",
                  "Switch to the WPA2/WPA3 transition mode unless a device here can't join it.")
        elif kind in ("WPA2_WPA3_PERSONAL", "WPA2_WPA3_ENTERPRISE"):
            if sec.get("pmfMode") == "DISABLED":
                a.add("recommended", "medium", "wifi.pmf-off", key, name, "has protected management frames turned off.",
                      "Set PMF to optional or required.")
            a.add("hardened", "low", "wifi.transition-mode", key, name,
                  f"is in WPA2/WPA3 transition mode{' with PMF optional' if sec.get('pmfMode') == 'OPTIONAL' else ''}, "
                  "which older clients need but which lets them connect with WPA2.",
                  "Move to WPA3 with PMF required once every client supports it.")
        elif kind in ("WPA3_PERSONAL", "WPA3_ENTERPRISE") and sec.get("pmfMode") not in (None, "REQUIRED"):
            a.add("hardened", "low", "wifi.pmf-not-required", key, name, f"uses WPA3 with PMF {sec.get('pmfMode', '').lower()}.", "Set PMF to required.")
        if kind and kind != "OPEN" and "groupRekeyIntervalSeconds" not in sec:
            rekey_missing += 1
        if not w.get("clientIsolationEnabled") and net.get("isolationEnabled") and zname != "Hotspot":
            a.add("recommended", "medium", "wifi.client-isolation", key, name,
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
    unguarded = a.group("essentials", "dhcp.unguarded", ((str(n.get("name")), n) for n in unguarded), "no DHCP guarding")
    if unguarded:
        a.add("essentials", "medium", "dhcp.unguarded", "*" if len(unguarded) > 1 else str(unguarded[0].get("name")), _names(unguarded),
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
                a.add("hardened", "medium", "firewall.mac-allow", str(p.get("name")), f"policy {p.get('name')}",
                      f"allows {src} -> {dst} by MAC address ({macs} addresses). Any device that copies one of those "
                      "MACs gets the same access." + ("" if p.get("loggingEnabled") else " Logging is off."),
                      "Match by IP with DHCP reservations, or by network, and turn on logging.")
        unlogged = [p for p in user if p.get("enabled") and p["action"]["type"] in ("BLOCK", "REJECT") and not p.get("loggingEnabled")]
        unlogged = a.group("recommended", "firewall.block-unlogged", ((str(p.get("name")), p) for p in unlogged), "block policy doesn't log")
        if unlogged:
            a.add("recommended", "low", "firewall.block-unlogged", "*" if len(unlogged) > 1 else str(unlogged[0].get("name")), _names(unlogged), f"{len(unlogged)} user-defined block policies don't log.",
                  "Turn on logging so blocked attempts show up.")
        disabled = [p for p in user if not p.get("enabled")]
        if disabled:
            a.grouped["firewall.disabled"] = sorted(str(p.get("name")) for p in disabled)
            a.add(None, "info", "firewall.disabled", "*", _names(disabled), f"{len(disabled)} user-defined policies are turned off.",
                  "Delete them if they're no longer needed.")

    # 5. mDNS
    for n in nets:
        if n.get("isolationEnabled") and n.get("mdnsForwardingEnabled"):
            a.add("recommended", "low", "mdns.isolated-forwarding", str(n.get("name")), f"network {n.get('name')}",
                  "is isolated but forwards mDNS, so its devices are still discoverable from other networks.",
                  "Fine for printers or casting; otherwise turn off mDNS forwarding.")

    # 6. Firmware
    waiting = [d for d in devices or [] if d.get("firmwareUpdatable")]
    waiting = a.group("essentials", "firmware.update-waiting", ((str(d.get("name")), d) for d in waiting), "firmware update waiting")
    if waiting:
        a.add("essentials", "medium", "firmware.update-waiting", "*" if len(waiting) > 1 else str(waiting[0].get("name")), _names(waiting),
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
    a.accepted.sort(key=lambda f: (rank.get(f["tier"], len(TIERS)), f["id"]))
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
        "accepted": [f for f in a.accepted if f["tier"] is None or rank[f["tier"]] <= rank[tier]],
        "unmatched_exceptions": sorted(set(exceptions) - a.used),
        "how_to_accept": ("To accept a finding on purpose, add its id to UNIFI_AUDIT_ACCEPT (';'-separated, optional "
                          "'= reason') and restart the server. Accepted findings don't count against the tier."
                          if shown else None),
        "not_checked": a.not_checked + [f"{x}: not in the Network API" for x in NOT_IN_API],
    }
