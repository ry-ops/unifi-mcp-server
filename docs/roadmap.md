# 🗺️ UniFi MCP Server roadmap

**Last updated:** December 20, 2026

## 🔍 Shakedown: December 5, 2026

The bundled specs were checked against [developer.ui.com/llms.txt](https://developer.ui.com/llms.txt), and the code against what the current APIs need. The offline tests pass (13 of 13), and the generated files match the bundled specs. The problem is that the bundled specs are out of date.

### What UniFi publishes now, and what we cover

| API | Latest | Bundled | Operations | Covered | Route |
|---|---|---|---|---|---|
| Network | **v11.1.61** | v11.0.97 | 79 | 73 | cloud connector `/proxy/network/integration` |
| Site Manager | v1.0.0 | v1.0.0 | 9 (+5 connector) | 9 | `api.ui.com` |
| Protect | **v7.4.114** | none | 83 | 0 | cloud connector `/proxy/protect/integration` |
| InnerSpace | **v1.3.23** | none | 6 | 0 | cloud connector `/proxy/innerspace/integration` |
| Mobility | **v1.0.0** | none | 8 | 0 | `api.ui.com/v1/mobility`, key needs `mobility` scope |

The README's "73/73 calls" badge is no longer true: Network 11.1.61 has 79 operations. Network versions 11.0.99, 11.0.103, 11.0.104 and 11.1.61 have shipped since 11.0.97.

### Network API calls with no tool (v11.0.97 → v11.1.61)

| Call | Operation | Tool it would generate | Safety |
|---|---|---|---|
| `GET /v1/sites/{siteId}/hotspot/guests` | getGuests | `list_hotspot_guests` | read |
| `GET /v1/sites/{siteId}/hotspot/guests/{guestId}` | getGuest | `get_hotspot_guest_details` | read |
| `DELETE /v1/sites/{siteId}/hotspot/guests/{guestId}` | unauthorizeGuest | `end_hotspot_guest_access` | destructive |
| `DELETE /v1/sites/{siteId}/hotspot/guests` | unauthorizeGuests | `end_hotspot_guest_access_by_filter` | destructive; ends up to 500 devices per call |
| `POST /v1/sites/{siteId}/hotspot/guests/{guestId}/personal-wifi-password` | issuePersonalWifiPassword | `issue_personal_wifi_password` | **must be marked destructive**: the old password stops working within seconds |
| `DELETE /v1/sites/{siteId}/hotspot/guests/{guestId}/personal-wifi-password` | revokePersonalWifiPassword | `revoke_personal_wifi_password` | destructive |

Schema changes in the calls we already cover:
- Firewall policies can match **source traffic by domain** (new `DOMAIN` variant of the source filter, `IntegrationFirewallPolicySourceDomainFilterDto`).
- Domain filters allow at most 10,000 domains and compare them case-insensitively, so entries that differ only in case are rejected as duplicates.
- Network filters: `matchOpposite` isn't supported for the External destination zone; for External, use the WAN and VPN client network IDs from that zone's `networkIds`.
- Guest authorization details include `voucherId`, so a guest can be traced back to the voucher it used.
- Network references can now be of type `WAN`. The `force` guard in step 4 needs to know about it.

### Protect API v7.4.114: 83 calls with no tool

All of them go through the same cloud connector and API key, so this is the biggest gap. By group:
- **Cameras** (9): list, get, patch, snapshot (`image/jpeg`), RTSPS stream create, get and delete, talkback session, **permanently disable the microphone (can't be undone)**
- **PTZ** (3): go to a preset, start a patrol, stop a patrol
- **Arm profiles** (7) and **external arm profiles** (7): list, create, update, delete, set current, enable or disable, arm or disarm
- **Alarm manager** (1): send a webhook
- **Sensors, lights, chimes, fobs, bridges, link stations, viewers** (3 each): list, get, patch
- **Sirens** (6): play, stop, test sound; **speakers** (5): test sound, stop siren; **relays** (4): activate an output; **alarm hubs** (4): trigger an output
- **Live views** (4); **NVR** (1); **app info** (1); **users** (2) and **identity users** (2)
- **Device asset files** (2): upload is `multipart/form-data`
- **POS transactions** (1)
- **WebSocket subscriptions** (3: devices, events, updates): these aren't request/response calls, so they need a helper that collects events for N seconds instead of one generated tool each

### InnerSpace API v1.3.23: 6 calls with no tool
Project data, floor plans, placed access points, placed switches, unplaced inventory, and plan asset download (`image/png` and `image/jpeg`). All read-only. Useful with Network data, for example to show where an offline AP is on the floor plan.

### Mobility API v1.0.0: 8 calls with no tool
Workspaces, workspace admins, devices, device detail, device clients, and three writes: device name, LAN/DHCP, and Wi-Fi. It lives at `api.ui.com/v1/mobility` (no connector), needs a key with the `mobility` app scope (`read:mobility` and `write:mobility`), and is limited to **100 requests per minute**.

### What the code needs before it can take on those APIs
- **The generator assumes every operation has an `operationId`.** Protect and InnerSpace have none, so `generate_tools.py` stops with a `KeyError`. It needs a fallback ID built from the method and path. The docs link needs one too, since Protect pages look like `get-v1camerasid`.
- **Binary responses get mangled.** `_request` always sends `Accept: application/json`, and for anything that isn't JSON it returns the first 2,000 characters of `r.text`. A camera snapshot or floor-plan image comes back as garbage. These calls should return MCP image content, or save the image to a file and return its path.
- **Bodies can only be JSON.** Protect's file upload needs `multipart/form-data`, and `describe_operation` only reads `application/json` bodies.
- **Only one connector prefix.** `NETWORK_PREFIX` is hard-coded. Protect and InnerSpace need `/proxy/protect/integration` and `/proxy/innerspace/integration` on the same console, and a clear error when the console doesn't run that application.
- **Safety hints only fit Network.** `DESTRUCTIVE_POSTS` lists 3 operations. Protect has many POSTs that set off physical things or can't be undone: siren play, relay activate, alarm-hub trigger, arm and disarm, PTZ, talkback, and disable-mic-permanently. Each one needs to be classified. `disable-mic-permanently` should be left out unless an opt-in flag turns it on.
- **Too much tool context.** Today's 87 tools already take about 114 KB of tool JSON (about 28k tokens). `list_acl_rules` alone is 3.4 KB because the whole filter table goes into its description. Adding Protect roughly doubles that. Options: a `UNIFI_APIS=network,protect,...` switch, and shorter list descriptions that leave the filter table to `describe_operation`.

### Bugs and rough edges in what exists now
- **`all_pages` has no cap.** Hotspot guests can reach 10,000, and big sites have thousands of clients. All of them go back to the model in one response. Add a `max_items` limit with a "truncated" flag.
- **No retry on 429 or temporary 5xx.** The connector answers 502 or 503 when the console is briefly unreachable, and Mobility is limited to 100 requests per minute. Respect `Retry-After` and retry GETs a few times with backoff. Turn "console offline" into a plain message instead of a raw 502.
- **`all_pages` reports the wrong `totalCount`** when it starts from `offset > 0`: it reports the number of items fetched. It also makes one extra empty request in that case.
- **A bad `UNIFI_TIMEOUT_S`** (for example `30s`) crashes the server at import with a `ValueError` and no useful message.
- **The `guest_access` playbook** should use the new hotspot guest tools to list who's on and end access, not only `execute_client_action`.
- **Versions and counts are written in many places.** The spec path and version are typed into `generate_tools.py` (twice: `SPECS` and the `commands.md` header), `tests/test_tools.py` (`SPECS`, and `73` in `test_network_operation_count`), the README badges and text, `docs/agent-card.json`, and the counts drawn into `toolbox.svg` and `safety.svg`. Each upgrade has to edit all of them by hand. Keep the spec list in one place, and add a test that checks the README and agent-card counts against `OPERATIONS`.
- **CI installs `uv` unpinned** with `pip install --user uv`. Use `astral-sh/setup-uv` pinned to a commit SHA, like `actions/checkout`.
- **`claude.yml`** runs on every pull request with `contents: write`. This is already in step 1.

### Known limits of the API (not bugs, but worth saying in the docs)
- `search_site` only searches connected clients. The Network API has no endpoint for offline or known clients.
- WebSocket subscriptions (Protect) can't be used through a request/response tool.
- Settings the Network API still doesn't expose are listed in step 1.

## 🚦 Development queue

Work happens in this order. Each step is its own pull request and release, so it can be reviewed and rolled back by itself. Steps that change existing behavior get a major version.

### 1. Docs and workflow hardening (after 3.0.1)
- [x] README: turn on MFA for the UniFi account. With remote management on, that login guards the whole network.
- [x] README: say that the API key is a full-admin credential (`UNIFI_READ_ONLY` is enforced by this server, not by the key), and how to rotate it.
- [x] Docs: list what the Network API can't reach, so the AI doesn't try. Checked against the v11.1.61 spec: PPSK *is* reachable (`presharedKeys`), so it came off the list; port VLANs, port forwarding, routes, firmware upgrades, client block/kick and admins went on. The list is in troubleshooting.md and in the server's MCP instructions, which the AI sees every session.
- [x] Docs: a change to the gateway's WAN, or to the network the console or access points connect through, can cut the cloud connector mid-change, and nothing rolls it back. Restarting the gateway does the same.
- [x] Docs: one line noting that client names, MACs and IPs go to the AI (done in 3.0.1, with the secret redaction).
- [x] `claude.yml`: run on pull requests only when `@claude` is mentioned in a review or review comment, like the issue triggers.

### 2. 2.3.0: Network API v11.1.61
- [x] Bundle `specs/network-v11.1.61.openapi.json`, drop 11.0.97, and regenerate: 79 Network tools, 93 in all
- [x] Mark `issue_personal_wifi_password` destructive (add `issuePersonalWifiPassword` to `DESTRUCTIVE_POSTS`)
- [x] `guest_access` playbook: use `list_hotspot_guests`, `end_hotspot_guest_access` and `end_hotspot_guest_access_by_filter`; ending guests by filter repeats until `unauthorizedGuestDeviceCount` is 0
- [x] Troubleshooting: the External zone rules for `matchOpposite` and `networkIds`; domain lists are case-insensitive with a 10,000 limit
- [x] Keep the spec list in one place, used by the generator, the `commands.md` header and the tests; a test checks the README and agent-card counts; `docs/safety.svg` is now generated from the tool hints
- [x] Live check of the 6 new calls on the UDM Pro (Network 11.1.61): reads return the guest list; per-guest actions sent a made-up ID got 404 `api.resource-not-found`; by-filter with a match-nothing filter ended 0 devices
- [ ] Happy-path check with a real test voucher guest (issue, revoke, end access); the site had no active guests
- [x] Update README badges and text, `agent-card.json`, `toolbox.svg` and `safety.svg`

### 3. 2.3.1: client hardening
- [x] `all_pages` stops at `UNIFI_MAX_ITEMS` (default 1,000) and returns `truncated: true` with how to continue; `totalCount` is the real total from any offset, with no extra empty page; full pages use each endpoint's largest page size
- [x] Retry reads on 429, 502, 503, 504 and dropped connections, and writes on 429 only, with backoff (1, 2, 4 s) and `Retry-After` (at most 30 s); plain messages for an offline console and rate limits
- [x] Check `UNIFI_TIMEOUT_S` (and the new `UNIFI_MAX_ITEMS`) and fail with a clear message
- [x] Shorter tool descriptions: filter tables become a field list, `describe_operation` returns `filterable_fields` and the docs link; shorter repeated parameter help. Tool JSON 123 KB → 104 KB, held by a test
- [x] CI: `astral-sh/setup-uv` pinned to the v10.4.2 commit SHA

### 4. 3.0.0: safe defaults (breaking)
- [x] `UNIFI_READ_ONLY` defaults to `true`; write tools need an explicit `false`. Values other than true/false (and 1/0, yes/no, on/off) stop startup.
- [x] Mark risky creates as destructive: `create_firewall_policy`, `create_acl_rule`, `create_network`, `create_wifi_broadcast`, `adopt_devices`. A new block rule or network can cause an outage as easily as a delete.
- [x] Guard `force` on deletes: `delete_network` lists what uses the network (including `WAN`) and `delete_wifi_broadcast` shows the broadcast; both delete only when the returned `confirm_force` code comes back, and the code changes if the references do. If references can't be read, force is refused.
- [ ] Report to Ubiquiti: `get_network_references` answers 500 for some networks (the default network and one VLAN on a UDM Pro, Network 11.1.61)

### 5. 3.0.1: keep secrets out of tool output
The console review (below) found that `get_wifi_broadcast_details` returns Wi-Fi passphrases in plain text, so any AI client that reads a Wi-Fi config receives the password. Hotspot guest tools return personal Wi-Fi passwords too (for admin keys).
- [x] Redact secrets in every tool result, error message, helper and resource by default. Fields come from the specs at generate time (`passphrase`, `password`, which covers Wi-Fi, pre-shared keys and guest passwords), with a name pattern as a backstop for responses the specs don't describe
- [x] `update_wifi_broadcast` (a full replace): `[REDACTED]` in the body is replaced with the current value before sending (pre-shared keys matched by network); a create with `[REDACTED]` is refused. Checked live as a dry run: every broadcast round-trips exactly
- [x] `UNIFI_SHOW_SECRETS=true` to opt out, documented next to a "what reaches the AI" note (which also covers that step 1 item)
- [x] Release notes: say which versions returned passphrases, and suggest rotating Wi-Fi passwords that an AI client may have read

### 6. Live-console review (no code)
- [x] Read-only review of a real console (UDM Pro, Network 11.1.61) against the audit checks below. Results stay private; what they mean for step 7:
  - **Zone membership matters more than per-network flags.** User-defined zones can exist with no networks in them, so their zone-pair policies do nothing, and every network can sit in Internal, where Internal→Internal is allowed by default. Segmentation then rests on `isolationEnabled` and IP-based policies. The audit has to read zones, networks and policies together.
  - **Open Wi-Fi with a MAC allowlist** showed up on IoT and printer SSIDs. MAC filtering isn't security (MACs are sent in the clear and easy to copy), and open networks aren't encrypted.
  - **DHCP guarding** can be on for most networks and off for one; a per-network check catches it.
  - **mDNS forwarding on isolated networks** lets discovery cross the isolation; flag it as a trade-off, not an error.
  - **MAC-based allow policies** (trust a device across VLANs by MAC) are spoofable; flag them.
  - **Not readable through the API:** `groupRekeyIntervalSeconds` (absent from Wi-Fi details), `connectionStateFilter` (absent from policy reads), and the mDNS proxy mode on most broadcasts (only present when set). Checks on these can't run.
  - Logging coverage and firmware state were fine and are already covered (`get_site_status`), so they're low priority.
  - `get_network_references` answered 500 for 2 of 6 networks (see step 4).

### 7. 3.1.0: `audit_network` (read-only)
A helper tool (`unifi_mcp/audit.py`) and a prompt of the same name. Checked live: it reproduced every finding of the manual review in step 6, in a 5 KB result.
- [x] Segmentation: networks per zone; each zone pair's default action, read from its catch-all system policy (index 2147483647); networks sharing a zone that allows traffic within it and aren't isolated; custom zones with no networks, flagged medium when user-defined policies point at them
- [x] Wi-Fi security: open SSIDs (high, and MAC allowlists named as no substitute); WPA2 only; PMF off, or optional in transition mode (info); client isolation off on broadcasts that carry isolated or Hotspot networks. Disabled broadcasts are skipped
- [x] Rogue DHCP: networks the gateway serves DHCP on without `dhcpGuarding`
- [x] Firewall: user-defined allow policies that match by MAC address (count of MACs, never the MACs), logging off; block policies without logging; disabled policies
- [x] mDNS: isolated networks that forward mDNS
- [x] `not_checked`: reads the console refused (other checks still run), lists cut at `UNIFI_MAX_ITEMS`, group rekey interval and Wi-Fi mDNS proxy mode when the console leaves them out, and the settings the API can't reach. Correction to step 6: `connectionStateFilter` *is* returned (on derived and system policies); group rekey is in the spec but this console doesn't return it
- [ ] Later: which zone pairs a user-defined policy actually opens or closes (needs policy order and filter overlap, not just the catch-all)

### 8. 3.2.0: blast-radius checks
Built from the uplink tree: every adopted device reports the device it uplinks to (`uplink.deviceId`), and the gateway has none. Clients report `uplinkDeviceId`. Checked live as a dry run (impact only, nothing sent): the gateway restart lists all 7 devices, the switch 6, a U6+ its mesh AP and a UDB, and leaf devices go straight through.
- [x] `execute_adopted_device_action` RESTART: the gateway (cuts the cloud connector) or a device others uplink through refuses first with what goes offline, how many clients connect through it, and a `confirm_impact` code
- [x] `execute_port_action` POWER_CYCLE: a port whose PoE is delivering power, on a switch other devices uplink through, refuses first with the candidates. The API doesn't say which device is on which port, so every device uplinking through that switch is listed. Ports not delivering power, and switches with nothing behind them, go straight through
- [x] Fails closed: if the topology can't be read, nothing is sent
- [x] CI: `pip-audit` scans the locked dependencies for CVEs on every pull request, on push to main and weekly (`.github/workflows/security.yml`)
- [ ] Later: narrow port candidates if the API starts reporting the uplink port (LLDP); ask Ubiquiti

### 9. 3.3.0: reviews by tier
Decided December 5, 2026: reviews come before Protect; setup only ever creates; the tiers are named Essentials, Recommended and Hardened. Each tier is a security target, and the review and the setup use the same three. Each finding names the lowest tier that requires it, so a review can say "meets Essentials; 4 changes to reach Recommended".
- [x] `audit_network(tier=...)`: findings tagged with a tier; returns the highest tier met, plus the gaps up to the one asked for
- [x] **Essentials:** no open Wi-Fi except Hotspot broadcasts with client isolation; WPA2 or better; DHCP guarding on every network the gateway serves; no firmware updates waiting
- [x] **Recommended:** WPA2/WPA3 at least, PMF not off; networks that share an allow-by-default zone are isolated or split into zones; client isolation on broadcasts carrying isolated networks; block policies log; no mDNS forwarding on isolated networks; no custom zones that separate nothing
- [x] **Hardened:** WPA3 with PMF required, and encrypted guest Wi-Fi; default block between every pair of zones that hold networks; no MAC-based allow policies; no internet access on camera and security networks (found by name: the API doesn't say what a network holds)
- [x] Accepted exceptions: every finding has an id (`rule:name`); `UNIFI_AUDIT_ACCEPT` lists the ones accepted on purpose, with optional reasons. They move to `accepted` and don't count against the tier; `rule:*` accepts a rule everywhere; grouped findings list each item's id; stale entries show in `unmatched_exceptions`. The setup plan (step 10) will skip them too
- [x] Prompt takes the tier; docs explain the tiers (network-playbook.md, "Review tiers"). Live: the review console meets none yet, with 3 Essentials gaps (two open Wi-Fi networks, DHCP guarding on PRINT), 8 Recommended and 3 Hardened

### 10. 3.4.0: setup plan (read-only)
- [x] `plan_network_setup(tier)`: new segments the tier needs (Guest for Essentials, IoT for Recommended, Cameras for Hardened) as ordered create steps with exact bodies, `$ref` links between steps, a free VLAN and /24 each, and a `plan_code`; every other gap as a manual step with its tool and why it isn't automatic. Reads only. Live dry run: the review console gets a Guest network and Wi-Fi; its IoT and SECURITY networks already cover the other segments, so moving them into their own zones is listed as manual
- [x] **Create only:** new networks, zones, Wi-Fi broadcasts and firewall policies. Never moves an existing network between zones, never deletes, never touches the WAN or the network the console and access points use
- [x] Says what the API can't do and the user must do in the UniFi app: port VLANs and profiles for wired devices, DHCP reservations, IDS/IPS, management VLAN

### 11. 3.5.0: apply a setup plan
- [x] `apply_network_setup`: runs a plan only with its `plan_code`, rebuilt from the live site first; creates in order (zones, networks, policies, Wi-Fi created off); fills `$ref`s; generates Wi-Fi passphrases server-side and never returns them (also scrubbed from error text); stops at the first error with the run id
- [x] Records each run in `setup-runs.json` (git-ignored); `undo_network_setup(run_id)` deletes exactly what that run made, newest first, leaves renamed objects alone, retries a failed lookup once and never treats an error as "already gone"
- [x] Live test with `mcp-test-*` objects, created disabled: 2 zones, 2 networks, the allow policy, and WPA2/WPA3 and WPA3 Wi-Fi all accepted; undo removed all 7, nothing left. Found on the way: Network 11.1.61 answers 500 to creating a network in the Hotspot zone, so Guest gets a zone of its own; and a lookup right after a related delete can fail briefly, which the first undo took for "gone" (fixed, and the leftover test zone removed)

### ✅ 12. 3.6.0: Protect API v7.4.114
- [x] Generator: operation IDs from method and path when the spec has none (`get-v1cameras`, which is also the developer.ui.com page name); the version from the file name when the spec says 0.0.0
- [x] Client: a connector prefix for each application; a 404 from Protect checks `/v1/meta/info` and says when the console doesn't run Protect
- [x] Binary responses: `protect_get_camera_snapshot` returns MCP image content
- [x] Multipart upload for `POST /v1/files/{fileType}` (base64 in, at most 10 MB, plain file names only)
- [x] Safety review of every Protect POST: siren, relay, alarm hub, arm and disarm, PTZ, RTSPS stream and talkback are destructive; `disable-mic-permanently` is only registered with `UNIFI_PROTECT_ALLOW_MIC_DISABLE=true`
- [x] `UNIFI_APIS=protect` switch: off by default, so users with no cameras don't load 81 extra tools (about 62 KB of tool descriptions)
- [x] `collect_protect_events(seconds, feed)` over the 3 WebSocket subscriptions (events, devices, updates), at most 60 s and 200 messages
- [x] Playbooks: `check_cameras`, `arm_protect`, `check_doorbell`. "What happened today" isn't possible: the API has no event history, only the live feed
- [ ] Live test against a console running Protect. The test console has no Protect; only the "not running" path was checked live

### ✅ 13. 3.7.0: InnerSpace and Mobility
- [x] InnerSpace v1.3.23 (`UNIFI_APIS=innerspace`): 6 read-only tools through the connector; floor-plan assets come back as images; `innerspace_offline_aps` puts devices that aren't online on their floor plans by MAC
- [x] Mobility v1.0.0 (`UNIFI_APIS=mobility`): 8 tools at `api.ui.com/v1/mobility`; the 3 PUTs are destructive and the Wi-Fi password is a secret field; a 403 names the missing key scope
- [x] Generator: parameter `$ref`s; operation ids keep `-` and `_`, as developer.ui.com page names do
- [ ] Live test with a key that has the InnerSpace and Mobility scopes. The test key gets 403 from both; the 403 message was checked live

### 14. Later
- [x] API key from the macOS Keychain (`security add-generic-password -s unifi-mcp-server -a UNIFI_API_KEY -w`) when `secrets.env` and the environment don't set one (3.8.0); the MCP client's own environment already works
- [ ] Typed request bodies for the most-used writes (firewall policy, network, Wi-Fi) instead of a free-form `body`
- [x] Optional local mode (direct to the console) using the same generated tools and a different base URL (3.11.0, `UNIFI_LOCAL_URL`)
- [x] Change previews: `preview_change` diffs a planned `update_*` or `patch_*` body against the object as it is now, including the fields a PUT would drop; secrets show only as changed (3.8.0)
- [ ] Multi-console mode: pick the console per call instead of per server
- [ ] Scheduled health summaries
- [x] A weekly workflow (`api-versions.yml`) runs `scripts/check_api_versions.py` against developer.ui.com/llms.txt and opens an issue for each API with a newer version (3.8.0)

### ✅ 15. 3.9.0: API refresh (December 20, 2026)
- [x] Protect v7.4.114 → v7.4.119 (#79). v7.4.118 and v7.4.119 are the same 83 operations and schemas as v7.4.114, content-identical; only the version moved
- [x] Site Manager v1.0.0 was edited in place on developer.ui.com: new `GET /v1/whoami` (key type, owner, scopes, and which surfaces it can reach), tags on every operation, and fuller SD-WAN enums. New tool `cloud_get_api_key_access`
- [x] `check_api_versions.py` also compares each bundled spec with the one published under the same version and reports `changed`; the weekly workflow opens a "changed on developer.ui.com (same version)" issue
- [x] Full scope check: developer.ui.com lists 5 APIs (Network, Site Manager, Protect, InnerSpace, Mobility); all 5 are bundled, every operation has a tool, and every bundled spec matches what's published
- [x] `unifi_health` adds `api_key`: type, expiry, app scopes, reach per surface, and warnings for an app in `UNIFI_APIS` the key can't reach or a key that expires within 14 days. A 401 from api.ui.com says where the key came from and how to replace it
- [x] `clients_by_device`: clients grouped by AP or switch, busiest first, APs with none; `port_report`: up/down per device, RJ45 links below 1 Gbps on gigabit-rated ports, PoE in `LIMITED` state
- [x] `UNIFI_API_KEY_COMMAND`: the key from any password manager's CLI at startup (no shell, first line of output, `UNIFI_API_KEY_COMMAND_TIMEOUT_S` for unlock prompts); order is `UNIFI_API_KEY`, then the command, then the Keychain. For running the server on several machines without copying the key
- [x] Live test, read-only, December 20, 2026, against the review console (UDM Pro, Network 11.1.61, 9 devices, 29 clients) with an ORG key: `cloud_get_api_key_access` (no expiry, Site Manager read-only, connector with writes, no Mobility grant), `unifi_health` with the new `api_key` section, `clients_by_device`, `port_report` (found one RJ45 port on the 24-port switch linked at 100 Mbps on a 1 Gbps port), `get_site_status`, `search_site`, `audit_network`, `plan_network_setup`, `preview_change`, and the key from `UNIFI_API_KEY_COMMAND`
- [x] 3.9.1: `port_report` lists a slow link under `expected_slow_links` when a UniFi device behind that switch tops out at that speed. The live console's one finding was a USP PDU Pro, whose only port is 100 Mbps (FE), on port 12 of the 24-port switch: a false alarm, confirmed by the user. The API gives a device's uplink switch but not the port, so a switch with more slow ports at a speed than devices that explain them keeps all of them flagged, with `maybe_expected` naming the devices
- [ ] `whoami` reports `appScope: []` and connector reach for an ORG key, yet InnerSpace still answers 403: reach isn't a promise per application, so `unifi_health` warns only on what `whoami` denies

### ✅ 16. 3.10.0: install anywhere, pick a size (December 20, 2026)
- [x] Published to PyPI as `unifi-cloud-mcp` (the name `unifi-mcp-server` belongs to another project): `uvx unifi-cloud-mcp`. The server moved into the package (`unifi_mcp/server.py`), the specs ship inside the wheel, settings and state live in `~/.config/unifi-mcp` and `~/.local/state/unifi-mcp` outside a checkout, and `main.py` still runs it from one
- [x] A Claude Code plugin (`plugin/`) in the repo's own marketplace (`.claude-plugin/marketplace.json`): it asks for the key (stored as a secret) or a key command, a profile and read-only mode, and runs `uvx unifi-cloud-mcp`. The playbooks become its skills, generated by `scripts/generate_skills.py`
- [x] Profiles: `UNIFI_PROFILE=lean` (26 tools, 27 KB read-only), `mean` (63, 65 KB; the default) or `angry` (114, 97 KB, every API). A playbook loads only when its profile has every tool it names
- [x] Playbooks before tools: `troubleshoot_client`, `find_physical_problems` and `check_api_key` chain existing tools instead of adding new ones
- [x] HTTP transport (`UNIFI_MCP_TRANSPORT=http`): Streamable HTTP at `/mcp`, a bearer token of 32+ characters required and compared in constant time, Host headers checked, 127.0.0.1 unless told otherwise. Checked live: no token or a wrong one gets 401, a foreign Host 421, and a client with the token lists tools and runs `unifi_health`
- [x] MCP Registry entry (`server.json`) and a release workflow: tag → tests → build → PyPI (trusted publishing) → MCP Registry (GitHub OIDC)
- [x] Community files: CONTRIBUTING, Code of Conduct, SECURITY (private reporting turned on), issue and pull request templates, CHANGELOG; LICENSE back to the plain MIT text
- [ ] Owner-approved writes (a second, out-of-band approval for each write): not now. Writes are off by default, MCP clients already ask before each tool call, and risky calls need a confirm code. Worth revisiting if the HTTP transport gets used with write mode on by several clients
- [x] Listed on Glama and in the MCP Registry once the first PyPI release is out

### ✅ 17. 3.11.0: try it, run it anywhere (December 20, 2026)
- [x] Tool descriptions: every ID argument names the call that lists it, every GET names the fields it returns, list calls name their one-item call, look-alike tools say when to use the other. Dropping pydantic's schema titles paid for it: every profile got smaller (mean, read-only: 66 KB)
- [x] Demo mode (`UNIFI_DEMO=true`): a made-up home network with problems planted for the helpers to find; no key, no traffic, always read-only
- [x] Local mode (`UNIFI_LOCAL_URL`): the specs' Local Console server, a key made on the console, its certificate pinned by SHA-256; Site Manager and Mobility drop out. Tested against a self-signed HTTPS stand-in, not yet a real console
- [x] MCP elicitation for forced deletes, restarts and power-cycles, with the confirm code as the fallback; progress notifications for `all_pages`; tools run in a worker thread
- [x] Playbooks: `report_internet_outages`, `whats_new`, `monthly_review`, `troubleshoot_camera`
- [x] Container image on ghcr.io (amd64, arm64, provenance attested) and `deploy/kubernetes`
- [x] OpenSSF Scorecard, weekly and on every push to main, with a README badge and findings in the Security tab
- [ ] Secret-scanning validity checks and non-provider patterns: GitHub leaves them off for this repo (they come with GitHub Secret Protection); secret scanning and push protection stay on
- [ ] Typed results (`outputSchema`): not now. Clients validate results against it, UniFi's answers don't always match its own specs, and it would add tens of KB to every profile. The "Returns" lines carry the field names instead
- [ ] "What changed since last week": skipped. It needs saved snapshots, so a new tool rather than a playbook; `whats_new` covers today's arrivals
- [ ] Listed on awesome-mcp-servers: pull request open (punkpeye/awesome-mcp-servers#23979)
- [ ] Docker's MCP catalog: on hold; Docker archived docker/mcp-registry on 2026-12-16, and the entry waits on a new route
- [x] Smithery and mcp.so: skipped. Smithery stopped taking submissions on 2026-10-31, and mcp.so now charges for a listing

### ✅ 18. Network API v11.1.65 (December 22, 2026)
- [x] Bundle `specs/network-v11.1.65.openapi.json` and drop 11.1.61 (#111). The two specs are the same apart from the version number: no operation, schema or field changed, so the 79 Network tools are unchanged

### ✅ 19. Protect API v7.4.120 (December 29, 2026)
- [x] Bundle `specs/protect-v7.4.120.openapi.json` and drop 7.4.119 (#116). The two files are byte-identical (the spec's own version field is 0.0.0 in both), so the 80 Protect tools are unchanged. The weekly check compares the bundled file with the one published for v7.4.120

## ✅ 2.2.0: Network API v11.0.97 (done)

- [x] Tools regenerated from the UniFi Network API v11.0.97 spec (same 73 operations, no paths added or removed)
- [x] Firewall policies gain `reportFlowEnabled` (report matched traffic in Insights Flows; defaults to true on create)
- [x] Wireless radios report `txPowerMode` (AUTO, LOW, MEDIUM, HIGH, CUSTOM, DISABLED), and the 0.9 GHz band / 802.11ah standard
- [x] Read tools checked against a live console (UDM Pro, Network 11.1.50)

## ✅ 2.1.0: verified writes, leaner project (done)

- [x] Every write endpoint verified against a live console (UDM Pro, Network 11.0.83): create, update and delete cycles on test objects, and device, port, client and adoption actions sent with an unknown ID so nothing restarts
- [x] `describe_operation` lists the fields of each variant (network management type, Wi-Fi type, firewall action and filters, DNS record type)
- [x] Rules the console enforces that the spec doesn't mention, documented in [troubleshooting.md](troubleshooting.md#400-on-a-create-or-update)
- [x] Docker image and workflow removed; the server runs with `uv`
- [x] Direct dependencies cut to `mcp`, `pydantic` and `requests`; security minimums for indirect packages kept as uv constraints

## ✅ 2.0.0: cloud-only, full Network API (done)

- [x] Every call goes to `api.ui.com` with one API key; Network calls use the Site Manager cloud connector
- [x] Console and default site auto-discovered (`UNIFI_CONSOLE_ID`, `UNIFI_SITE_ID` to pin them)
- [x] One tool for each of the 73 operations in the UniFi Network API v10.6.106
- [x] One tool for each of the 9 Site Manager API v1.0.0 operations (the connector itself excluded)
- [x] Tools generated from the bundled OpenAPI specs (`scripts/generate_tools.py`), so a new API version is a regenerate
- [x] `docs/commands.md` generated from the same source
- [x] Repo tidied: docs under `docs/`, code under `unifi_mcp/`, stale generated reports removed
- [x] MCP tool annotations (read-only, destructive, idempotent) on every tool
- [x] `UNIFI_READ_ONLY=true` mode
- [x] `describe_operation` returns the full request schema; `list_operations` lists coverage
- [x] Offset and token pagination with `all_pages`
- [x] Path values encoded and checked, so IDs can't walk the proxied path; requests limited to `api.ui.com`
- [x] Logs on stderr only, so stdout stays clean for MCP ([#39](https://github.com/ry-ops/unifi-mcp-server/issues/39))
- [x] Offline test suite covering every operation, run in CI with a check that generated files match the specs
- [x] Every read endpoint verified against a live console (UDM Pro, Network 11.0.81)

### Removed in 2.0.0

These depended on reaching the console directly, or called endpoints that aren't in the Network API:

- Local console mode (`UNIFI_GATEWAY_HOST`, `UNIFI_GATEWAY_PORT`, `UNIFI_VERIFY_TLS`)
- Classic API login with username and password, and the WLAN toggle built on it
- UniFi Protect and Access tools
- `block_client`, `unblock_client`, `kick_client`, `locate_device`
- The 26 hand-written status, host-listing and debug tools, replaced by `unifi_health`, `get_site_status`, `search_site` and the generated tools

[troubleshooting.md](troubleshooting.md#a-tool-you-expected-is-missing) maps old tools to new ones.
