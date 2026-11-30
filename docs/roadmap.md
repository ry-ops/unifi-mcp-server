# 🗺️ UniFi MCP Server roadmap

**Last updated:** November 29, 2026

## 🚦 Development queue

Work happens in this order. Each step is its own pull request and release, so it can be reviewed and rolled back by itself. Steps that change existing behavior get a major version.

### 1. 2.2.1: docs and workflow hardening
- [ ] README: turn on MFA for the UniFi account. With remote management on, that login guards the whole network.
- [ ] README: say that the API key is a full-admin credential (`UNIFI_READ_ONLY` is enforced by this server, not by the key), and how to rotate it.
- [ ] Docs: list what the Network API can't reach, so the AI doesn't try: IGMP snooping and querier, STP port modes (Edge/Infrastructure), BPDU guard and loop protection, port profiles, DHCP reservations, PPSK, SafeOps, UPnP, management VLAN, IDS/IPS, backups.
- [ ] Docs: a change to the gateway's WAN, or to the network the console or access points connect through, can cut the cloud connector mid-change, and nothing rolls it back. Restarting the gateway does the same.
- [ ] Docs: one line noting that client names, MACs and IPs go to the AI.
- [ ] `claude.yml`: run on pull requests only when `@claude` is mentioned, like the issue triggers.

### 2. 3.0.0: safe defaults (breaking)
- [ ] `UNIFI_READ_ONLY` defaults to `true`; write tools need an explicit `false`.
- [ ] Mark risky creates as destructive: `create_firewall_policy`, `create_acl_rule`, `create_network`, `create_wifi_broadcast`, `adopt_devices`. A new block rule or network can cause an outage as easily as a delete.
- [ ] Guard `force` on deletes: check `get_network_references` first, and refuse `force` unless the caller confirms what will be orphaned.

### 3. Live-console review (no code)
- [ ] Read-only review of a real console's settings against the audit checks below, including the ones the API can't see. The results decide which checks step 4 includes first.

### 4. 3.1.0: `audit_network` playbook (read-only)
- [ ] Segmentation: `isolationEnabled` and `internetAccessEnabled` per network.
- [ ] mDNS scope: `mdnsForwardingEnabled` per network; Wi-Fi mDNS proxy set to custom allow/block policies rather than auto. Warn that isolating a network blocks discovery across networks.
- [ ] Rogue DHCP: `dhcpGuarding.trustedDhcpServerIpAddresses` set on each network.
- [ ] Wi-Fi security: `pmfMode`, WPA3 or WPA2/WPA3, `clientIsolationEnabled` on guest and IoT, `groupRekeyIntervalSeconds`.
- [ ] Firewall: user-defined policies use `connectionStateFilter` for return traffic and `loggingEnabled` where it matters. Note that built-in policies can't be edited and user-defined order is per zone pair.

### 5. 3.2.0: blast-radius checks
- [ ] `restart_device`: warn when the device is the gateway (cuts the cloud connector) or carries other devices' uplinks.
- [ ] Power-cycle: check what's on the port first, and refuse an AP or switch uplink without explicit confirmation.

### 6. Later
- [ ] API key from the macOS Keychain or the MCP client instead of plain-text `secrets.env`
- [ ] UniFi Protect API through the same cloud connector, generated from its spec
- [ ] Typed request bodies for the most-used writes (firewall policy, network, Wi-Fi) instead of a free-form `body`
- [ ] Optional local mode (direct to the console) using the same generated tools and a different base URL; the only route to settings the cloud API lacks
- [ ] Change previews: show the diff between the current object and a planned `update_*` body (also catches edits made in the UniFi app since the last read)
- [ ] Multi-console mode: pick the console per call instead of per server
- [ ] Scheduled health summaries
- [ ] Watch developer.ui.com for a Network API newer than 11.0.97 and regenerate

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
