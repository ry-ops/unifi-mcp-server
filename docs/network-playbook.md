# 📚 UniFi MCP Server: network playbook

Things to ask, and the tools the AI uses to answer. Every tool is listed in [commands.md](commands.md). `site_id` is optional everywhere; leave it out to use the default site.

## 🟢 Health and status

| Ask | Tools |
|---|---|
| "Is my UniFi setup working?" | `unifi_health` |
| "Is anything offline?" / "Any firmware updates waiting?" | `get_site_status` |
| "How's the gateway doing: CPU, memory, uptime?" | `list_adopted_devices` → `get_latest_adopted_device_statistics` |
| "What version of Network is the console running?" | `get_application_info` |
| "List every console on my account." | `cloud_list_hosts` |
| "Audit my network's security." / "Does my network meet Hardened?" | `audit_network` with `tier` (read-only; the tier the site meets, the gaps with a fix each, plus what it couldn't check) |
| "How was my ISP's latency and packet loss today?" | `cloud_get_isp_metrics` (type `5m` or `1h`) |

## 🔎 Finding things

| Ask | Tools |
|---|---|
| "Find the device called pve01." / "Who has 10.0.0.42?" | `search_site` |
| "Which clients are wired?" | `list_connected_clients` with `filter` `type.eq('WIRED')` |
| "Who's signed in to the guest Hotspot?" | `list_hotspot_guests`; add `authorization.voucherId.eq(<id>)` to see who used one voucher |
| "Which devices are U6 access points?" | `list_adopted_devices` with `filter` `name.like('U6*')` |
| "Any devices waiting to be adopted?" | `list_devices_pending_adoption` |
| "What uses the VLAN 30 network?" | `list_networks` → `get_network_references` |

List tools return 25 items by default. Ask for "all of them" and the AI passes `all_pages=true`.

## 🟡 Changing things (the AI should confirm first)

| Ask | Tools |
|---|---|
| "Restart the laundry AP." | `search_site` → `execute_adopted_device_action` `{"action": "RESTART"}`; for the gateway or a device others uplink through, the first call returns what would go offline and a `confirm_impact` code to send back once you agree |
| "Power-cycle the camera on switch port 7." | `get_adopted_device_details` → `execute_port_action` with `port_idx` 7, `{"action": "POWER_CYCLE"}`; if access points or switches uplink through that switch, the first call lists them (the API can't say which is on port 7) and returns a `confirm_impact` code |
| "Give the guest laptop an hour online." | `list_connected_clients` → `execute_client_action` `{"action": "AUTHORIZE_GUEST_ACCESS", "timeLimitMinutes": 60}` |
| "Make 10 one-day vouchers." | `generate_vouchers` (check the fields with `describe_operation`) |
| "Kick everyone in room 101 off the Hotspot." | `list_hotspot_guests` with `guestDetails.roomNumber.eq('101')` → confirm → `end_hotspot_guest_access_by_filter` with the same filter, repeated until `unauthorizedGuestDeviceCount` is 0 |
| "Give the guest in room 12 a new Wi-Fi password." | `list_hotspot_guests` → confirm → `issue_personal_wifi_password` (the old password stops working within seconds) |
| "Turn off the guest Wi-Fi." | `list_wifi_broadcasts` → `get_wifi_broadcast_details` → `update_wifi_broadcast` with `enabled: false` (leave the passphrase as `[REDACTED]`; the server keeps the current one) |
| "Adopt the new switch." | `list_devices_pending_adoption` → `adopt_devices` |
| "Delete the old IoT network." | `get_network_references` → `delete_network`; with `force=true` the first call returns what would be orphaned and a `confirm_force` code to send back once you agree |

`update_*` tools replace the whole object (PUT), so the AI should fetch the current object, change only what you asked, and send it all back. `patch_firewall_policy` is the one partial update.

> **Changes that can cut the connection:** the server reaches the console through UniFi's cloud connector. Changing the gateway's WAN, or the network the console and access points use, or restarting the gateway, can drop that link mid-change with nothing to roll it back. Do those on site.

## 🔴 Firewall and policy (use the `change_firewall_safely` playbook)

1. **Read:** `list_firewall_zones`, `list_firewall_policies` (82 policies is normal; most are built-in).
2. **Schema:** `describe_operation("create_firewall_policy")`.
3. **Confirm:** the AI shows you the JSON it plans to send.
4. **Act:** `create_firewall_policy`, `update_firewall_policy` or `patch_firewall_policy`.
5. **Check:** `get_user_defined_firewall_policy_ordering` with the source and destination zone IDs; `reorder_user_defined_firewall_policies` to move it.

The same pattern works for ACL rules (`*_acl_rule*`), DNS policies (`*_dns_policy`) and traffic matching lists (`*_traffic_matching_list`), which firewall policies can reference.

## Review tiers

`audit_network` reviews a site against one of three tiers. Each tier includes the ones before it, and every finding names the lowest tier that requires fixing it, so the result reads like "meets Essentials; 8 gaps to Recommended". The default is `recommended`.

| Tier | Requires |
|---|---|
| **Essentials** | No open Wi-Fi except Hotspot broadcasts with client isolation (and no MAC allowlists in place of encryption); WPA2 or better; DHCP guarding on every network the gateway serves; no firmware updates waiting |
| **Recommended** | WPA2/WPA3 at least, with PMF on; networks that share an allow-by-default zone are isolated or split into zones; client isolation on broadcasts carrying isolated networks; block policies log; no mDNS forwarding on isolated networks; no custom zones that separate nothing |
| **Hardened** | WPA3 with PMF required, and encrypted guest Wi-Fi; default block between every pair of zones that hold networks; no MAC-based allow policies; no internet access on networks named like camera or security networks |

### Accepting a finding on purpose

Some findings are deliberate: an open Wi-Fi network for printers that can't do WPA, say. Every finding has an `id` (`rule:name`). List the ones you accept in `UNIFI_AUDIT_ACCEPT` (in `secrets.env` or your MCP client's environment), separated by `;`, each with an optional reason after `=`, then restart the server:

```bash
UNIFI_AUDIT_ACCEPT="wifi.open:Printers = old printers can't do WPA; dhcp.unguarded:Lab; firmware.update-waiting:*"
```

Accepted findings move to `accepted`, with their reason, and don't count against the tier, so a site can "meet Essentials" with exceptions you chose. `rule:*` accepts a rule everywhere. A finding that lists several things (several networks, policies or devices) also lists each one's `id`, so you can accept them one at a time. An entry that no longer matches anything, for example after a rename, shows up in `unmatched_exceptions`.

Rules: `wifi.open`, `wifi.wpa2-only`, `wifi.pmf-off`, `wifi.transition-mode`, `wifi.pmf-not-required`, `wifi.client-isolation`, `dhcp.unguarded`, `firmware.update-waiting`, `zone.shared-allow`, `zone.unused`, `zone.policies-match-nothing`, `zone.default-allow`, `network.camera-internet`, `firewall.mac-allow`, `firewall.block-unlogged`, `mdns.isolated-forwarding` (and the notes `network.no-internet`, `firewall.disabled`, which no tier counts).

A later release will turn a review's gaps into a setup plan that only creates new things (networks, zones, Wi-Fi, policies) and never moves or deletes what's there.

## Filter cheat sheet

| Want | Filter |
|---|---|
| Exact match | `state.eq('ONLINE')` |
| Wildcard | `name.like('U7*')` |
| One of several | `model.in('U6+','U7 Pro')` |
| Combine | `and(type.eq('WIRELESS'),name.like('*iPhone*'))` |
| Either | `or(name.like('pve*'),name.like('k3s*'))` |

The fields each list tool can filter on are in its description.

## Prompt playbooks built into the server

| Playbook | What it walks the AI through |
|---|---|
| `check_unifi_health` | `unifi_health`, then `get_site_status`, then a short summary |
| `restart_device` | find, confirm, `execute_adopted_device_action` |
| `change_firewall_safely` | the five firewall steps above |
| `guest_access` | find the guest, authorize, or use vouchers for many guests; list Hotspot guests and end their access |
| `audit_network` | takes a `tier`; says which tier the site meets, explains the gaps tier by tier, says what couldn't be checked, changes nothing unless asked |
