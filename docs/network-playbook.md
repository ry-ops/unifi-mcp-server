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
| "Plan what it would take to reach Recommended." | `plan_network_setup` with `tier` (read-only: the new segments to create, then the other gaps as manual steps) |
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

### Planning a setup

`plan_network_setup` turns a tier into a plan, and changes nothing. The plan only creates: it adds new segments next to your network and never moves an existing network between zones, never edits or deletes anything, and never touches the WAN or the network the console and access points use. Existing devices keep connecting as before; you move devices to the new segments when you're ready.

| Tier | Segment it adds, if the site doesn't have one |
|---|---|
| Essentials | **Guest**: its own zone and an isolated network, plus a Guest Wi-Fi with client isolation |
| Recommended | **IoT**: its own zone and network, a policy so Internal can reach IoT (IoT can't start connections into Internal), and an IoT Wi-Fi |
| Hardened | **Cameras**: its own zone and a network with no internet access (Protect works locally); Wi-Fi is WPA3 |

Each new network gets a free VLAN and /24, isolation and DHCP guarding. Wi-Fi is created **turned off**, and its passphrase is generated when the plan is applied and only shown in the UniFi app. A network whose name already matches a segment (guest, IoT, camera or security) counts as that segment; if it shares a zone with other networks, moving it is listed as a manual step. Accept `setup.segment:Guest` (or `IoT`, `Cameras`) in `UNIFI_AUDIT_ACCEPT` to leave a segment out.

Everything else the review found is under `manual`, with the tool that would make the change and why it isn't automatic (it edits something existing, or older devices might not rejoin). Port VLANs for wired devices, DHCP reservations, IDS/IPS and the management VLAN aren't in the API at all. The plan returns a `plan_code`.

### Applying a plan

With `UNIFI_READ_ONLY=false`, `apply_network_setup` runs a plan:

1. `plan_network_setup` with a tier; show the user the steps.
2. If they agree, `apply_network_setup` with the same tier and the `plan_code`. The plan is rebuilt from the live site first; if anything changed, the code no longer matches and nothing is created, and you get the new plan to show instead.
3. Steps run in order (zones, networks, policies, Wi-Fi). Each Wi-Fi passphrase is generated on the server and never returned; read it in the UniFi app. Wi-Fi is created **turned off**: turn it on when you're ready to move devices.
4. The result has a `run_id`. `undo_network_setup` with that `run_id` deletes exactly what the run created, newest first, and leaves alone anything renamed since. If a step fails, the run stops there and the error gives the `run_id` to undo what was made.

Runs are recorded in `setup-runs.json` (in a checkout, next to `main.py`, git-ignored; installed with `uvx` or `pip`, in `~/.local/state/unifi-mcp/`), so undo works across restarts.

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

Each is an MCP prompt; the Claude Code plugin also installs it as a skill, like `/unifi-cloud:monthly-review`. Which ones load depends on the [profile](../README.md#profiles).

| Playbook | What it walks the AI through |
|---|---|
| `check_unifi_health` | `unifi_health`, then `get_site_status`, then a short summary |
| `troubleshoot_client` | find the client, its access point or switch, that device's load and port, and the likely cause |
| `find_physical_problems` | offline devices, slow cables, power-limited PoE, busy and idle access points (`port_report`, `clients_by_device`) |
| `check_api_key` | what the key can reach, when it expires, which scopes are missing (cloud mode) |
| `report_internet_outages` | ISP metrics grouped into incidents: downtime, loss and latency, as a timeline you can send your ISP |
| `whats_new` | devices waiting for adoption, newly adopted devices, clients that joined today |
| `monthly_review` | firmware, audit gaps, stale firewall rules, VPNs, vouchers, key expiry and outages, in one report |
| `restart_device` | find the device, confirm, `execute_adopted_device_action` |
| `change_firewall_safely` | the five firewall steps above |
| `guest_access` | find the guest, authorize, or use vouchers for many guests; list Hotspot guests and end their access |
| `audit_network` | takes a `tier`; says which tier the site meets, explains the gaps tier by tier, says what couldn't be checked, changes nothing unless asked |

With `UNIFI_APIS=protect`: `check_cameras`, `troubleshoot_camera` (an offline camera: its switch port, PoE power, cable, access point, a snapshot), `arm_protect` and `check_doorbell`.

All of them work against the demo network too (`UNIFI_DEMO=true`), which has a problem planted for most of them to find.
