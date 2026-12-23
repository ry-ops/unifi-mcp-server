<p align="center">
  <img src="docs/hero.svg" width="100%" alt="You ask your AI about your UniFi network and the UniFi MCP Server answers with its tools: 101 by default, all 79 UniFi Network API calls among them, and 15 playbooks. It reaches the console through UniFi's cloud at api.ui.com, straight over the LAN with the console's certificate pinned, or answers from a made-up demo network. Three examples, answered by the demo network: an offline access point, a 10 Mbps cable found by the find_physical_problems playbook, and a security audit. Built on UniFi's current APIs: Network v11.1.65, Site Manager v1.0.0, Protect v7.4.119, InnerSpace v1.3.23, Mobility v1.0.0.">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/tools-101-1f7cff" alt="101 tools">
  <img src="https://img.shields.io/badge/Network%20API-79%2F79%20calls-3ec7ff" alt="All 79 Network API calls">
  <img src="https://img.shields.io/badge/playbooks-11-b58cff" alt="11 prompt playbooks">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12+-3ddc84" alt="Python 3.12+"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-FastMCP-ff8a5c" alt="MCP"></a>
  <a href="https://github.com/ry-ops/unifi-mcp-server/releases"><img src="https://img.shields.io/github/v/release/ry-ops/unifi-mcp-server?color=1f7cff" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-8b96ad" alt="MIT"></a>
  <a href="https://github.com/ry-ops/unifi-mcp-server/actions/workflows/api-versions.yml"><img src="https://img.shields.io/github/actions/workflow/status/ry-ops/unifi-mcp-server/api-versions.yml?label=UniFi%20API%20versions" alt="UniFi API versions check"></a>
  <a href="https://pypi.org/project/unifi-cloud-mcp/"><img src="https://img.shields.io/pypi/v/unifi-cloud-mcp?color=1f7cff&label=PyPI" alt="PyPI"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/ry-ops/unifi-mcp-server"><img src="https://api.scorecard.dev/projects/github.com/ry-ops/unifi-mcp-server/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/projects/18474"><img src="https://www.bestpractices.dev/projects/18474/badge" alt="OpenSSF Best Practices"></a>
  <a href="https://glama.ai/mcp/servers/ry-ops/unifi-mcp-server"><img src="https://glama.ai/mcp/servers/ry-ops/unifi-mcp-server/badges/score.svg" alt="unifi-mcp-server on Glama" height="20"></a>
</p>

<p align="center"><b>Ask your UniFi network anything.</b> An MCP server that gives Claude, or any MCP client, the whole UniFi Network API, every one of its 79 calls, through UniFi's cloud at <code>api.ui.com</code> (one API key, no VPN, no console IP) or <b>straight to the console on your LAN</b>.<br>Every tool is <b>generated from UniFi's official API specs</b>, a <b>weekly check</b> catches new API versions, it's <b>read-only out of the box</b>, and a <b>demo network</b> lets you try it without a UniFi account.</p>

<p align="center"><code>uvx unifi-cloud-mcp</code> · in Claude Code: <code>/plugin marketplace add ry-ops/unifi-mcp-server</code> · <code>docker run -i --rm -e UNIFI_API_KEY ghcr.io/ry-ops/unifi-mcp-server</code><br>Just looking? <code>UNIFI_DEMO=true uvx unifi-cloud-mcp</code></p>

<p align="center">
  <a href="#what">What it does</a> ·
  <a href="#toolbox">Toolbox</a> ·
  <a href="#setup">Setup</a> ·
  <a href="#profiles">Profiles</a> ·
  <a href="#local-mode">Local mode</a> ·
  <a href="#safety">Safety</a> ·
  <a href="#updating">New API versions</a> ·
  <a href="#layout">Layout</a> ·
  <a href="#a2a">A2A</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

---

<!-- mcp-name: io.github.ry-ops/unifi-mcp-server -->

<a id="what"></a>

## ✨ What it does

- 🧬 **Generated from UniFi's official specs.** Each API tool is built from the OpenAPI specs UniFi publishes on developer.ui.com, so names, parameters and request bodies match the API exactly, and a new API version is a regenerate, not a rewrite. A weekly job checks developer.ui.com and opens an issue when UniFi ships a new version or changes a spec in place.
- 📡 **On UniFi's current APIs.** Every tool is built from the newest spec UniFi publishes on developer.ui.com: Network v11.1.65, Site Manager v1.0.0, Protect v7.4.119, InnerSpace v1.3.23 and Mobility v1.0.0. A weekly check compares them with developer.ui.com; when UniFi ships a newer version, or edits a spec without changing its version, it opens an issue to regenerate the tools.
- 🌐 **Covers the whole Network API.** One tool for each of the 79 operations in the UniFi Network API v11.1.65: devices, clients, networks, Wi-Fi, firewall zones and policies, ACL rules, DNS policies, traffic matching lists, hotspot vouchers and guests, switching, VPN and WAN.
- ☁️ **Works from anywhere.** By default every call goes to `api.ui.com` with your API key and reaches the console through UniFi's cloud connector. The server finds your console and site by itself, and `unifi_health` says what your key can reach and when it expires.
- 🏠 **Or straight to the console.** Set `UNIFI_LOCAL_URL` and the Network, Protect and InnerSpace tools talk to the console on your LAN, at the local address UniFi's specs list, with a key made on the console and its certificate pinned. It keeps working when the internet or UniFi's cloud doesn't. See [Local mode](#local-mode).
- 🛰️ **Sees your whole account.** 10 Site Manager tools list your consoles, sites and devices, ISP metrics, and SD-WAN configs.
- 🔎 **Has shortcuts for common questions.** `get_site_status` sums up a site in one call, `search_site` finds a client or device by name, MAC or IP, `audit_network` reviews security against a tier (Essentials, Recommended or Hardened), `describe_operation` returns the exact request schema before a create or update, and `preview_change` diffs a planned update against the object as it is now.
- 🔌 **Spots physical problems.** `port_report` flags copper ports that linked at 100 or 10 Mbps although they're rated for a gigabit or more, which is usually a bad cable or jack, and PoE ports that can't give a device all the power it asks for. A link that a UniFi device behind the switch can't run any faster, like a USP PDU Pro's 100 Mbps management port, is listed as expected instead. `clients_by_device` shows which access point or switch each client connects through, busiest first, and which access points have no clients.
- ✅ **Tested on a real console.** All 89 API tools have been run against a UniFi Dream Machine Pro through the cloud. Write tools created, changed and deleted test objects; restart, power-cycle and guest-access tools were sent a made-up ID so nothing rebooted and no one was cut off.
- 🧭 **Reviews your security.** `audit_network` checks a site against one of three tiers (Essentials, Recommended, Hardened), says which one it meets, and gives a fix for each gap. Findings you've chosen on purpose can be accepted so they stop counting. `plan_network_setup` turns a tier into a create-only plan (new Guest, IoT or Cameras segments next to your network), and in write mode `apply_network_setup` runs it and `undo_network_setup` takes it back.
- 🧯 **Guards the risky calls.** Wi-Fi passwords never reach the AI, forced deletes show what they'd orphan, and restarts or power-cycles that would take other devices down show the impact and wait for your yes: asked in your MCP client's own dialog when it supports elicitation, or as a confirm code the AI has to send back.
- 🏷️ **Tool descriptions that guide the AI.** Every ID argument names the tool that lists it, every read names the fields it returns, and look-alike tools say when to use the other, so the AI picks the right call the first time. Long list fetches report progress.
- 📹 **UniFi Protect too, if you want it.** `UNIFI_APIS=protect` adds a tool for each Protect API call: cameras, snapshots the AI can look at, lights, sensors, sirens, relays, chimes and arm profiles, plus `collect_protect_events` to listen to the live event feed. `UNIFI_APIS=innerspace` adds InnerSpace floor plans and `innerspace_offline_aps`, which puts offline access points on them; `UNIFI_APIS=mobility` adds UniFi Mobility routers.
- 🛡️ **Read-only until you say otherwise.** Out of the box, only the tools that read are registered. Every tool is marked read-only, write or destructive, and `UNIFI_READ_ONLY=false` turns on the ones that can change your network.
- 🎚️ **Lean, mean or aNgRy.** Pick how many tools your AI carries: `lean` keeps the essentials in about 27 KB of context, `mean` (the default) has every Network and Site Manager call, `angry` adds Protect, InnerSpace and Mobility. See [Profiles](#profiles).
- 🐳 **Runs where you want it.** `uvx unifi-cloud-mcp`, the Claude Code plugin, a container image for amd64 and arm64 at `ghcr.io/ry-ops/unifi-mcp-server`, [Kubernetes manifests](deploy/kubernetes/README.md), or over HTTP with a bearer token for a remote client.
- 🧪 **Try it without UniFi.** Set `UNIFI_DEMO=true` and it answers from a made-up home network: no account, no API key, nothing sent anywhere, nothing changed. The demo has problems planted for the tools to find.
- 📒 **Playbooks that chain the tools.** Rather than a tool for every question, playbooks walk the AI through existing tools: troubleshoot a client or a camera, find physical problems, report internet outages, show what's new, run a monthly review, check the API key, restart a device safely, change the firewall, run guest access, audit the network. In Claude Code they install as skills.

**Ask things like:**

> *"Is anything on my network offline?"*
> *"Which clients are wired right now?"*
> *"Power-cycle port 7 on the office switch."*
> *"Make 10 guest Wi-Fi vouchers that last a day."*
> *"Block the Hotspot zone from reaching the Internal zone, then show me where the rule landed."*
> *"How was my ISP's latency over the last day?"*
> *"Audit my network's security. Does it meet Recommended?"*
> *"Which access point has the most clients?"*
> *"Is any cable on my switches running at 100 Mbps?"*
> *"Why is the living room TV buffering?"*
> *"Was the internet down last night? Give me something to send my ISP."*
> *"What's new on my network this week?"*
> *"Run the monthly review."*
> *"Why is the driveway camera offline?"*

<a id="toolbox"></a>

## 🧰 The toolbox

<p align="center">
  <img src="docs/toolbox.svg" width="100%" alt="101 tools: 12 helpers, 79 Network API tools in 13 groups, and 10 Site Manager tools. 63 only read, 4 create something harmless, 34 can disrupt the network. 3 read-only resources, 11 playbooks, and two ways in: through api.ui.com and the cloud connector, or straight to the console on your LAN.">
</p>

<!-- tools:start (generated by scripts/generate_tools.py; don't edit by hand) -->

**101 tools:** 12 helpers, 79 Network API tools in 13 groups, and 10 Site Manager tools. 63 only read, 4 create something harmless, and 34 can disrupt the network. Plus 3 resources and 11 prompt playbooks.

| Group | Tools |
|---|---|
| **Helpers** (12) | `unifi_health`, `get_site_status`, `search_site`, `clients_by_device`, `port_report`, `audit_network`, `plan_network_setup`, `preview_change`, `list_operations`, `describe_operation`; write mode only: `apply_network_setup`, `undo_network_setup` |
| **Supporting Resources** (8) | `list_countries`, `list_dpi_applications`, `list_dpi_application_categories`, `list_device_tags`, `list_radius_profiles`, `list_vpn_servers`, `list_site_to_site_vpn_tunnels`, `list_wan_interfaces` |
| **Application Info** (1) | `get_application_info` |
| **UniFi Devices** (8) | `list_devices_pending_adoption`, `list_adopted_devices`, `adopt_devices`, `remove_unadopt_device`, `get_adopted_device_details`, `execute_adopted_device_action`, `execute_port_action`, `get_latest_adopted_device_statistics` |
| **Sites** (1) | `list_local_sites` |
| **Access Control (ACL Rules)** (7) | `list_acl_rules`, `create_acl_rule`, `get_user_defined_acl_rule_ordering`, `reorder_user_defined_acl_rules`, `delete_acl_rule`, `get_acl_rule`, `update_acl_rule` |
| **Clients** (3) | `list_connected_clients`, `get_connected_client_details`, `execute_client_action` |
| **DNS Policies** (5) | `list_dns_policies`, `create_dns_policy`, `delete_dns_policy`, `get_dns_policy`, `update_dns_policy` |
| **Firewall** (13) | `list_firewall_policies`, `create_firewall_policy`, `get_user_defined_firewall_policy_ordering`, `reorder_user_defined_firewall_policies`, `delete_firewall_policy`, `get_firewall_policy`, `patch_firewall_policy`, `update_firewall_policy`, `list_firewall_zones`, `create_custom_firewall_zone`, `delete_custom_firewall_zone`, `get_firewall_zone`, `update_firewall_zone` |
| **Hotspot** (11) | `end_hotspot_guest_access_by_filter`, `list_hotspot_guests`, `end_hotspot_guest_access`, `get_hotspot_guest_details`, `revoke_personal_wifi_password`, `issue_personal_wifi_password`, `delete_vouchers`, `list_vouchers`, `generate_vouchers`, `delete_voucher`, `get_voucher_details` |
| **Networks** (6) | `list_networks`, `create_network`, `delete_network`, `get_network_details`, `update_network`, `get_network_references` |
| **Switching** (6) | `list_lags`, `get_lag_details`, `list_mc_lag_domains`, `get_mc_lag_domain`, `list_switch_stacks`, `get_switch_stack` |
| **Traffic Matching Lists** (5) | `list_traffic_matching_lists`, `create_traffic_matching_list`, `delete_traffic_matching_list`, `get_traffic_matching_list`, `update_traffic_matching_list` |
| **WiFi Broadcasts** (5) | `list_wifi_broadcasts`, `create_wifi_broadcast`, `delete_wifi_broadcast`, `get_wifi_broadcast_details`, `update_wifi_broadcast` |
| **Site Manager** (10) | `cloud_list_devices`, `cloud_list_hosts`, `cloud_get_host_by_id`, `cloud_get_isp_metrics`, `cloud_query_isp_metrics`, `cloud_list_sd_wan_configs`, `cloud_get_sd_wan_config_by_id`, `cloud_get_sd_wan_config_status`, `cloud_list_sites`, `cloud_get_api_key_access` |

**Resources** (3, read-only, by URI):

- `unifi://health`: the same report as unifi_health
- `unifi://sites/{site_id}/devices`: every adopted device on a site
- `unifi://sites/{site_id}/clients`: every connected client on a site

**Prompt playbooks** (11):

- `check_unifi_health`: unifi_health, then get_site_status, then a short summary
- `troubleshoot_client`: find the client, its AP or switch, that device's load and port, and the likely cause
- `find_physical_problems`: offline devices, slow cables, power-limited PoE, busy and idle APs
- `check_api_key`: what the key can reach, when it expires, which scopes are missing
- `restart_device`: find the device, confirm, restart
- `change_firewall_safely`: read, schema, confirm, act, check
- `guest_access`: authorize guests, vouchers, list and end Hotspot access
- `audit_network`: review against a tier, explain the gaps, change nothing
- `report_internet_outages`: ISP metrics grouped into incidents: downtime, loss, latency, a timeline for the ISP
- `whats_new`: devices waiting for adoption, newly adopted devices, clients that joined today
- `monthly_review`: firmware, audit gaps, stale firewall rules, VPNs, vouchers, key expiry, outages

**With `UNIFI_APIS=protect`: 81 more tools** for UniFi Protect v7.4.119: 1 helper and 80 Protect API tools in 22 groups. 39 only read, 7 create something harmless, and 35 can disrupt (arm or disarm, sirens, relays, PTZ, stream and talkback access). Plus 4 playbooks.

| Group | Tools |
|---|---|
| **Protect helper** (1) | `collect_protect_events` |
| **Information about application** (1) | `protect_get_application_information` |
| **Viewer information & management** (3) | `protect_get_viewer_details`, `protect_patch_viewer_settings`, `protect_get_all_viewers` |
| **Live view management** (4) | `protect_get_live_view_details`, `protect_patch_live_view_configuration`, `protect_get_all_live_views`, `protect_create_live_view` |
| **Camera PTZ control & management** (3) | `protect_start_a_camera_ptz_patrol`, `protect_stop_active_camera_ptz_patrol`, `protect_move_ptz_camera_to_preset` |
| **Alarm manager integration** (1) | `protect_send_a_webhook_to_the_alarm_manager` |
| **Arm profile management** (14) | `protect_get_all_arm_profiles`, `protect_create_arm_profile`, `protect_set_current_arm_profile`, `protect_update_arm_profile`, `protect_delete_arm_profile`, `protect_enable_arm_alarm`, `protect_disable_arm_alarm`, `protect_get_external_arm_profiles`, `protect_create_an_external_arm_profile`, `protect_get_an_external_arm_profile`, `protect_update_an_external_arm_profile`, `protect_delete_an_external_arm_profile`, `protect_arm_an_external_arm_profile`, `protect_disarm_an_external_arm_profile` |
| **Light information & management** (3) | `protect_get_light_details`, `protect_patch_light_settings`, `protect_get_all_lights` |
| **Camera information & management** (9) | `protect_get_camera_details`, `protect_patch_camera_settings`, `protect_get_all_cameras`, `protect_create_rtsps_streams_for_camera`, `protect_delete_camera_rtsps_stream`, `protect_get_rtsps_streams_for_camera`, `protect_get_camera_snapshot`, `protect_permanently_disable_camera_microphone` (also needs `UNIFI_PROTECT_ALLOW_MIC_DISABLE=true`), `protect_create_talkback_session_for_camera` |
| **Sensor information & management** (3) | `protect_get_sensor_details`, `protect_patch_sensor_settings`, `protect_get_all_sensors` |
| **Siren information & management** (6) | `protect_get_siren_details`, `protect_patch_siren_settings`, `protect_get_all_sirens`, `protect_play_siren`, `protect_stop_siren`, `protect_test_siren_sound` |
| **Fob information & management** (3) | `protect_get_fob_details`, `protect_patch_fob_settings`, `protect_get_all_fobs` |
| **Relay information & management** (4) | `protect_get_relay_details`, `protect_patch_relay_settings`, `protect_get_all_relays`, `protect_activate_relay_output` |
| **Speaker information & management** (5) | `protect_get_speaker_details`, `protect_patch_speaker_settings`, `protect_get_all_speakers`, `protect_test_speaker_sound`, `protect_stop_speaker_siren` |
| **Bridge information & management** (3) | `protect_get_bridge_details`, `protect_patch_bridge_settings`, `protect_get_all_bridges` |
| **Link station information & management** (3) | `protect_get_link_station_details`, `protect_patch_link_station_settings`, `protect_get_all_link_stations` |
| **Alarm hub information & management** (4) | `protect_get_alarm_hub_details`, `protect_patch_alarm_hub_settings`, `protect_get_all_alarm_hubs`, `protect_trigger_alarm_hub_output` |
| **NVR information & management** (1) | `protect_get_nvr_details` |
| **Device asset file management** (2) | `protect_upload_device_asset_file`, `protect_get_device_asset_files` |
| **Chime information & management** (3) | `protect_get_chime_details`, `protect_patch_chime_settings`, `protect_get_all_chimes` |
| **Protect User information** (2) | `protect_get_user_details`, `protect_get_all_users` |
| **UniFi Identity User information** (2) | `protect_get_identity_user_details`, `protect_get_all_identity_users` |
| **Point of sale event ingestion** (1) | `protect_ingest_a_pos_transaction` |

**Protect playbooks** (4):

- `check_cameras`: list cameras and their state, then a snapshot of the one asked about
- `troubleshoot_camera`: an offline camera: its switch port, PoE power, cable, access point, a snapshot
- `arm_protect`: show arm profiles, confirm, then arm or disarm
- `check_doorbell`: doorbell camera state, a snapshot, and recent rings from the live feed

**With `UNIFI_APIS=innerspace`: 7 more tools** for UniFi InnerSpace v1.3.23: 1 helper and 6 InnerSpace API tools. All of them only read.

| Group | Tools |
|---|---|
| **InnerSpace helper** (1) | `innerspace_offline_aps` |
| **InnerSpace API** (6) | `innerspace_get_project_data_for_integration`, `innerspace_list_floor_plans`, `innerspace_list_access_points`, `innerspace_list_switches`, `innerspace_list_unplaced_device_inventory`, `innerspace_download_plan_asset_file` |

**With `UNIFI_APIS=mobility`: 8 more tools** for UniFi Mobility v1.0.0: 8 Mobility API tools in 4 groups. 5 only read, 3 can disrupt (rename a router, replace its LAN and DHCP or its Wi-Fi name and password).

| Group | Tools |
|---|---|
| **Workspaces** (2) | `mobility_list_workspaces`, `mobility_list_workspace_admins` |
| **Devices** (2) | `mobility_list_devices`, `mobility_get_device_detail` |
| **Device Configuration** (3) | `mobility_update_device_name`, `mobility_update_lan_dhcp_settings`, `mobility_update_wifi_settings` |
| **Clients** (1) | `mobility_list_device_clients` |

<!-- tools:end -->

The full list, with each tool's HTTP call and whether it changes anything, is in [docs/commands.md](docs/commands.md). It's generated from the specs, so it always matches the code.

**List tools** take `offset`, `limit` and a `filter` (for example `state.eq('ONLINE')` or `and(type.eq('WIRED'),name.like('pve*'))`), plus `all_pages=true` to fetch every page, up to `UNIFI_MAX_ITEMS` (1,000 by default). Past that, the result says `truncated` and how to continue. Each list tool's description names the fields it can filter on; `describe_operation` gives the functions each field allows. **`site_id` is optional** everywhere; leave it out to use the default site.

<a id="setup"></a>

## 🚀 Setup

You need [`uv`](https://github.com/astral-sh/uv) (it brings Python 3.12+ itself), and a UniFi console with remote management turned on and linked to your UniFi account.

> **Just looking?** `UNIFI_DEMO=true uvx unifi-cloud-mcp` runs against a made-up home network: no UniFi account, no API key, nothing sent anywhere, and nothing can be changed. It has a few problems planted for the tools to find: an offline access point, a firmware update waiting, a damaged cable, power-limited PoE, Wi-Fi without PMF, a camera network with internet access.
>
> **Or try it in your browser.** The [Glama listing](https://glama.ai/mcp/servers/ry-ops/unifi-mcp-server) runs the same demo network: browse every tool, check the server's quality score, and call the tools online with [MCP Inspector](https://glama.ai/mcp/inspector).

**1. Secure the account, then get an API key.**

- **Turn on multi-factor authentication** for your UniFi account first. With remote management on, that login reaches your whole network from the internet, and so does anything holding a key it created.
- At [unifi.ui.com](https://unifi.ui.com), go to **Settings → API Keys** and choose **Create New API Key**. Use the account that owns the console: a key from another account sees no consoles.
- **Treat the key like the account's password.** A personal key reaches every console the account owns, and an organization key every console in the organization. Assume it can make any change the API allows: `UNIFI_READ_ONLY` limits what this server does, not what the key can do.
- **To rotate it:** create a new key, put it in `secrets.env`, restart the server and run `unifi_health`, then delete the old key at unifi.ui.com. Do the same right away if the key may have leaked.

**2. Install.** Pick one:

- **Claude Code plugin:** `/plugin marketplace add ry-ops/unifi-mcp-server`, then `/plugin install unifi-cloud@ry-ops`. It asks for the key (kept in Claude Code's credential store) or a command that prints it, a profile, read-only mode, and optionally local mode or the demo network, and installs the playbooks as skills. Skip to step 4.
- **From PyPI:** nothing to install ahead of time; your MCP client runs `uvx unifi-cloud-mcp` (step 5). Settings go in `~/.config/unifi-mcp/secrets.env` or the client's environment.
- **Container:** `docker run -i --rm -e UNIFI_API_KEY ghcr.io/ry-ops/unifi-mcp-server` (amd64 and arm64, from 3.11.0). For a cluster, [`deploy/kubernetes`](deploy/kubernetes/README.md) runs it over HTTP with a token, read-only and non-root.
- **From a checkout,** to hack on it:

```bash
git clone https://github.com/ry-ops/unifi-mcp-server && cd unifi-mcp-server
uv sync
cp secrets.env.example secrets.env
```

**3. Configure.** Put your key in `secrets.env` (git-ignored in a checkout; `~/.config/unifi-mcp/secrets.env` otherwise, or a file named by `UNIFI_ENV_FILE`). Environment variables work too, and win over the file. Running it on more than one machine? Keep the key in your password manager and set `UNIFI_API_KEY_COMMAND` to the command that prints it, e.g. `op read op://Homelab/unifi-mcp/credential` or `bw get password unifi-mcp`: the key then lives in one place, and rotating it is one edit. Or make one key per machine, named after it, so a lost laptop costs one key. On macOS you can also keep the key in the Keychain: run `security add-generic-password -s unifi-mcp-server -a UNIFI_API_KEY -w` (it asks for the key) and leave `UNIFI_API_KEY` unset. The first found wins: `UNIFI_API_KEY`, then `UNIFI_API_KEY_COMMAND`, then the Keychain.

```bash
UNIFI_API_KEY=your_api_key

# Optional
UNIFI_CONSOLE_ID=   # only needed if your account has more than one console
UNIFI_SITE_ID=      # only needed if the console has several sites and none is "default"
UNIFI_READ_ONLY=true  # the default; false turns on tools that change the network
UNIFI_PROFILE=mean    # lean, mean or angry: how many tools (see Profiles)
UNIFI_TIMEOUT_S=30  # seconds, 1-600
UNIFI_MAX_ITEMS=1000  # most items all_pages returns
UNIFI_SHOW_SECRETS=false  # true shows Wi-Fi passphrases and guest passwords to the AI
UNIFI_AUDIT_ACCEPT=   # audit findings you accept on purpose, e.g. "wifi.open:Printers = can't do WPA"
UNIFI_APIS=           # extra apps, comma-separated: protect, innerspace (floor plans), mobility
UNIFI_PROTECT_ALLOW_MIC_DISABLE=false  # true registers the one tool that disables a camera mic for good
```

**4. Check it.** Ask your AI to run `unifi_health`, or open the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector uvx unifi-cloud-mcp   # in a checkout: uv run mcp dev main.py
```

**5. Connect your MCP client.** For Claude Code without the plugin:

```bash
claude mcp add unifi -- uvx unifi-cloud-mcp
```

For Claude Desktop, Cursor and other clients, add this to the MCP config (`claude_desktop_config.json` for Claude Desktop):

```json
{
  "mcpServers": {
    "unifi": {
      "command": "uvx",
      "args": ["unifi-cloud-mcp"],
      "env": { "UNIFI_PROFILE": "mean" }
    }
  }
}
```

From a checkout, run `uv run --directory /absolute/path/to/unifi-mcp-server python main.py` instead. Configs that already run `main.py` keep working.

<a id="profiles"></a>

## 🎚️ Profiles: lean, mean or aNgRy

Every tool's name, description and schema sits in your AI's context on every turn, so fewer tools leave more room for your network's data. `UNIFI_PROFILE` picks how many (case doesn't matter, so `aNgRy` works):

| Profile | What's in it | Read-only | With writes |
|---|---|---|---|
| `lean` | The essentials: health, site status, search, devices, clients, networks, Wi-Fi, firewall, ports, ISP metrics, key access, the audit | 26 tools · 27 KB | 30 tools · 32 KB |
| `mean` (default) | Every Network and Site Manager API call, plus the helpers | 63 tools · 66 KB | 101 tools · 109 KB |
| `angry` | Everything: Protect, InnerSpace and Mobility too | 114 tools · 99 KB | 196 tools · 183 KB |

Writes stay off in every profile until `UNIFI_READ_ONLY=false`. A playbook only loads when the profile has every tool it uses. Need a call that `lean` leaves out? `list_operations` and `describe_operation` still cover all of them, so the AI can tell you which profile adds it.

### From another machine: HTTP with a token

By default the server talks to one MCP client over stdio. To share one server with clients on other machines, serve it over Streamable HTTP:

```bash
UNIFI_MCP_TRANSPORT=http UNIFI_MCP_AUTH_TOKEN="$(openssl rand -hex 32)" uvx unifi-cloud-mcp
# MCP at http://127.0.0.1:8765/mcp; clients send: Authorization: Bearer <token>
```

- **A token is required**, 32 characters or more; without one the server won't start. It's checked on every request.
- **It listens on 127.0.0.1** unless `UNIFI_MCP_HOST` says otherwise (`UNIFI_MCP_PORT` sets the port). It's plain HTTP: to reach it from elsewhere, use a private network such as Tailscale or WireGuard, or a TLS reverse proxy, never the open internet.
- **Host headers are checked** against localhost and the listening address; add names with `UNIFI_MCP_ALLOWED_HOSTS`, e.g. `unifi.tailnet.ts.net:*`.
- **Anyone with the token can use every loaded tool,** so keep read-only on unless you need writes, and rotate the token like a password.

<a id="local-mode"></a>

### Local mode: straight to the console

The same API runs on the console itself; UniFi's specs list it as the "Local Console" server. Local mode uses it instead of the cloud connector:

```bash
UNIFI_LOCAL_URL=https://192.168.1.1          # the console's address, https only
UNIFI_API_KEY=key_made_on_the_console          # UniFi Network > Settings > Control Plane > Integrations
UNIFI_LOCAL_CERT_SHA256=AB:CD:...              # the console's certificate, pinned (see below)
```

- **Use a key made on the console.** A key from unifi.ui.com doesn't work locally, and a local key doesn't work in the cloud.
- **Pin the certificate.** Consoles use a self-signed certificate, so the system's CAs reject it. Read its fingerprint once, from a machine on the same network: `openssl s_client -connect 192.168.1.1:443 </dev/null 2>/dev/null | openssl x509 -noout -fingerprint -sha256`. If the console has a certificate from a CA you trust, set `UNIFI_LOCAL_CA_BUNDLE` to that CA's file instead. There is no setting that skips the check: an unchecked connection would let anything on the path read the key.
- **What you lose:** Site Manager (`cloud_*`) and Mobility live at api.ui.com, so they aren't loaded, and neither is the `check_api_key` playbook. Everything else works the same, read-only by default.
- **What you gain:** no dependency on UniFi's cloud or your internet link, lower latency, and API traffic that stays on your LAN.

<a id="safety"></a>

## 🔒 Safety

<p align="center">
  <img src="docs/safety.svg" width="100%" alt="101 tool tiles: 63 that only read, 4 that create something harmless, and 34 that can disrupt the network (delete, replace, restart, or a risky create). When UNIFI_READ_ONLY is true, the default, the 38 tiles that can change the network fade out and the count drops from 101 tools to 63.">
</p>

- **Read-only by default.** Since 3.0.0 the server registers only the 63 tools that can't change anything unless `UNIFI_READ_ONLY=false` is set. A missing setting never means "may change the network", and a value that isn't true or false stops the server at startup.
- **38 tools can change your network.** 4 create things that can't cut traffic (firewall zones, DNS policies, traffic matching lists, vouchers). 34 can disrupt it: they delete, replace or restart things, end a guest's access, or create the kind of object that can cause an outage as easily as a delete (firewall policies, ACL rules, networks, Wi-Fi, adopted devices). The **playbooks** tell the AI to read first, fetch the schema, and confirm with you. Apart from forced deletes, risky restarts and power-cycles, and setup plans (below), the **tools themselves don't enforce confirmation**, so keep your MCP client's tool approval on.
- **Secrets stay out of the AI's context.** Since 3.0.1, Wi-Fi passphrases and Hotspot guest passwords come back as `[REDACTED]`, in results and in error messages. Send `[REDACTED]` back in `update_wifi_broadcast` and the server keeps the current password. `UNIFI_SHOW_SECRETS=true` turns this off. **Versions before 3.0.1 returned Wi-Fi passphrases** from `get_wifi_broadcast_details`; if an AI client read your Wi-Fi config with one, consider changing those passwords.
- **What does reach the AI:** names, MAC and IP addresses of clients and devices, network and firewall settings. That's what the tools are for, so use an MCP client and model provider you're comfortable sharing that with.
- **Some changes can cut the server off mid-change.** In cloud mode everything goes through UniFi's cloud connector, which runs on the console; in local mode, through the console's own address. Changing the gateway's WAN, or the network the console and access points use (usually the default network), or restarting the gateway, can drop that link partway through. Nothing rolls a half-applied change back, and the AI can't reach the console to fix it. Make those changes on site or with a way back in.
- **Restarts and power-cycles show what they'd take down.** Since 3.2.0, restarting the gateway (which also cuts this server's connection) or a device others uplink through, and power-cycling a powered port on a switch others uplink through, don't run on the first call. They return the devices that would go offline and a `confirm_impact` code, and only run when that code comes back. A device with nothing behind it restarts right away. Since 3.11.0, if your MCP client supports elicitation, the server asks you directly in the client's own dialog instead of the AI relaying the code; saying no, or closing the dialog, changes nothing. Forced deletes work the same way.
- **Forced deletes show what they'd orphan.** `delete_network` and `delete_wifi_broadcast` with `force=true` don't delete on the first call. They return what still uses the object and a `confirm_force` code, and only delete when that code comes back. If the references change in between, the code stops working.
- **Protect actions that reach the physical world are marked destructive.** Arming or disarming, sirens and test sounds, relays and alarm-hub outputs, PTZ moves, and RTSPS stream or talkback access. Permanently disabling a camera microphone can't be undone, so it isn't registered unless `UNIFI_PROTECT_ALLOW_MIC_DISABLE=true` is set as well.
- **Every tool carries MCP hints** (`readOnlyHint`, `destructiveHint`, `idempotentHint`), so clients that respect them can auto-approve reads and stop on the rest.
- **`UNIFI_READ_ONLY=true`** (the default) registers only the 63 tools that can't change anything.
- **Retries are careful.** Reads are retried up to 3 times on 429, 502, 503 and 504 or a dropped connection, honoring `Retry-After`. Writes are retried only on 429, which means the request wasn't processed, so a change is never sent twice.
- **Requests only go to one host.** `api.ui.com`, or in local mode only the console at `UNIFI_LOCAL_URL`, whose certificate is pinned or checked against your CA; there's no setting that turns certificate checking off. The server refuses any other host, and it encodes path values and rejects ones like `..` or `a/b`, so a crafted ID can't reach a different path behind the cloud connector.
- **Dependencies are scanned for CVEs** with `pip-audit` on every pull request and weekly, and Dependabot opens updates, the container's base images included. CodeQL checks every pull request, and [OpenSSF Scorecard](https://scorecard.dev/viewer/?uri=github.com/ry-ops/unifi-mcp-server) rates the project's security practices weekly.
- **Releases are traceable.** PyPI uploads use trusted publishing from the release workflow, and each container image carries a signed build-provenance attestation (`gh attestation verify oci://ghcr.io/ry-ops/unifi-mcp-server:<version> -R ry-ops/unifi-mcp-server`).
- **Never commit real keys.** `secrets.env` is git-ignored; the tracked template is `secrets.env.example`.

**How the tools were tested.** Every API tool has been run against a UniFi Dream Machine Pro through the cloud. The tools that change a network created, changed and deleted `mcp-test-*` objects, with the network and Wi-Fi created disabled. Restart, power-cycle, client and adoption actions were sent a made-up ID, so the console refused them and nothing rebooted. The 6 hotspot guest tools added in 2.3.0 were checked on Network 11.1.61: the reads returned the live guest list, and ending access, issuing and revoking a personal Wi-Fi password were sent a made-up guest ID and refused with 404.

<!-- coverage:start (generated by scripts/generate_tools.py; don't edit by hand) -->

**Test coverage.** 153 automated tests run on every pull request, with no console and no key; the live column says what has also been run against real hardware.

| Area | Tools | Live on real hardware | What the automated tests check |
|---|---:|---|---|
| Network API | 79 | ✅ Yes. All of them, on a UDM Pro: reads on 11.0.81, writes on 11.0.83 (create, change and delete `mcp-test-*` objects; device, port, client and adoption actions sent a made-up ID), the 6 hotspot guest tools on 11.1.61. | One tool per spec operation; each sends its method and path; paging, retries, path checks, secret redaction, the confirm-before-impact guards. |
| Site Manager API | 10 | ✅ Yes. All of them, through the cloud; `cloud_get_api_key_access` again on December 20, 2026. | Method and path; cursor paging stops at `UNIFI_MAX_ITEMS`; key scope and expiry warnings. |
| Helpers | 12 | ✅ Yes. On Network 11.1.61, December 20, 2026: the 8 that read the network, read-only; `apply_network_setup` and `undo_network_setup` created and removed 7 disabled test objects. `list_operations` and `describe_operation` read the bundled specs and make no request. | Audit findings and tiers, setup plans and undo, blast-radius checks, port and client reports, change previews. |
| Playbooks | 15 | Prompts, not calls: each runs the tools tested in the rows above. | Every tool a playbook names exists; a playbook loads only with its tools; the plugin's skills match the playbooks. |
| Protect API (`UNIFI_APIS=protect`) | 81 | ⬜ Not yet. The test console has no Protect; only the answer for a console without Protect was checked live. | Opt-in; physical and access actions marked as disruptive; snapshots come back as images; uploads; the event listener; Protect in the demo. |
| InnerSpace API (`UNIFI_APIS=innerspace`) | 7 | ⬜ Not yet. The test key has no InnerSpace scope; only the missing-scope answer was checked live. | Opt-in; paths and hints; the missing-scope message; offline APs placed on their floor plan. |
| Mobility API (`UNIFI_APIS=mobility`) | 8 | ⬜ Not yet. The test key has no Mobility scope; only the missing-scope answer was checked live. | Opt-in; paths and hints; the missing-scope message. |
| Local mode (`UNIFI_LOCAL_URL`) | – | 🟡 Partly. Against a self-signed HTTPS stand-in for the console; not yet a real console. | A pinned certificate or a CA bundle reaches the console; a wrong fingerprint or an unchecked certificate fails; the URL must be bare HTTPS. |
| Demo network (`UNIFI_DEMO=true`) | – | A made-up network by design; the Glama listing runs it too. | The helpers find every planted problem; writes are refused before any request. |
| HTTP transport | – | Runs on your machine; nothing UniFi-side to test. | A token of 32+ characters is required and checked on every request. |
| Container image | – | Built and smoke-tested (amd64) on every change that touches it; releases add arm64. | The same suite runs against the code the image is built from. |

<!-- coverage:end -->

<p align="center">
  <img src="docs/live-test.svg" width="100%" alt="A replay of the live test of all 32 tools that change a network, on a UniFi Dream Machine Pro running Network 11.0.83. Each create adds an mcp-test object to the site map; updates follow; restart, power-cycle, client, adopt and unadopt actions are sent to an unknown ID and refused with 404 while every real device stays online; the deletes remove every test object. 32 of 32 passed and nothing was left behind.">
</p>

<a id="updating"></a>

## 🔄 When UniFi ships a new API version

The tools are generated from the OpenAPI specs in [`specs/`](specs), copied unchanged from [developer.ui.com](https://developer.ui.com/llms.txt).

1. Download the new `openapi.json` into `specs/` as `<api>-v<version>.openapi.json` and point `SPECS` in [`scripts/generate_tools.py`](scripts/generate_tools.py) at it. That list is the only place spec files are named; the version comes from the spec itself.
2. Run `python3 scripts/generate_tools.py`. It rewrites `unifi_mcp/tools.py`, `docs/commands.md`, `docs/safety.svg`, and the tool list and every tool count in this README.
3. Run `uv run python -m unittest discover -s tests`. The tests fail if any operation in the spec lacks a tool, a tool sends the wrong request, or the counts and versions in this README or `docs/agent-card.json` no longer match the tools. `docs/toolbox.svg` is drawn by hand; update its counts too.

CI runs the same tests and checks that the generated files match the specs. A weekly workflow compares [developer.ui.com/llms.txt](https://developer.ui.com/llms.txt) with `specs/` and opens an issue when a newer version is out, or when UniFi changes a published spec without changing its version (it happens: Site Manager v1.0.0 gained `GET /v1/whoami` that way).

<a id="layout"></a>

## 📁 Project layout

| Path | What's in it |
|---|---|
| `unifi_mcp/server.py` | The MCP server: registers the tools, helpers, resources and playbooks, by profile (`main.py` runs it from a checkout) |
| `unifi_mcp/http_transport.py`, `paths.py` | The token-protected HTTP transport; where specs, `secrets.env` and state files live |
| `unifi_mcp/audit.py`, `setup_plan.py`, `apply_setup.py` | The tiered review, the create-only setup plan, and applying or undoing it |
| `unifi_mcp/media.py`, `protect_events.py` | Snapshots and floor plans as images, uploads, and Protect's live event feed |
| `unifi_mcp/guards.py`, `redact.py` | Confirm codes for forced deletes, restarts and power-cycles; secrets kept out of results |
| `unifi_mcp/client.py` | HTTP client for `api.ui.com` or, in local mode, the console: auth, console and site discovery, pagination, path checks, certificate pinning |
| `unifi_mcp/mcp_features.py` | Confirmations through MCP elicitation, progress for `all_pages`, tools run in a worker thread |
| `unifi_mcp/demo.py` | The made-up network `UNIFI_DEMO=true` answers from |
| `unifi_mcp/tools.py` | One function per API operation, **generated**; don't edit by hand |
| `specs/` | The OpenAPI specs the tools are generated from |
| `plugin/`, `.claude-plugin/` | The Claude Code plugin and its marketplace; `plugin/skills/` is **generated** from the playbooks by `scripts/generate_skills.py` |
| `server.json` | The MCP Registry entry |
| `Dockerfile`, `deploy/kubernetes/` | The container image (`ghcr.io/ry-ops/unifi-mcp-server`) and manifests to run it in a cluster |
| `scripts/generate_tools.py` | Generates `unifi_mcp/tools.py`, `docs/commands.md`, `docs/safety.svg` and the README's tool list and counts from `specs/` |
| `tests/` | Offline tests, no network or key needed |
| `docs/` | Command reference, playbook, troubleshooting, roadmap, agent card, README images, social preview |

<a id="a2a"></a>

## 🤝 Agent-to-agent (A2A)

[`docs/agent-card.json`](docs/agent-card.json) describes this server to other agents: 12 skills (site health, devices, clients, networks and Wi-Fi, security policy, hotspot, switching and reference data, the cloud account, API discovery, and the opt-in Protect, InnerSpace and Mobility), the tools and playbooks behind each, how to authenticate in the cloud or in local mode, and which tools need confirmation.

<a id="troubleshooting"></a>

## 🩺 Troubleshooting

<details>
<summary><b>Start with <code>unifi_health</code></b></summary>

It lists the consoles your key can see, the console and site the server picked, and the Network application version, or the exact error.
</details>

<details>
<summary><b>"No consoles on this UniFi account"</b></summary>

The key works but belongs to an account that doesn't own the console. Create the key while signed in as the console's owner, and check that remote management is on in the console's settings.
</details>

<details>
<summary><b>"Several consoles found" or "Several sites found"</b></summary>

Set `UNIFI_CONSOLE_ID` or `UNIFI_SITE_ID` to one of the IDs in the message, or pass `site_id` to a tool.
</details>

<details>
<summary><b>401 Unauthorized</b></summary>

The key is wrong, revoked, expired, or has a stray space. The error says where the key came from (`secrets.env`/environment, `UNIFI_API_KEY_COMMAND`, or the Keychain). Make a new one at unifi.ui.com. Once it works, `unifi_health` shows its type, expiry and what it can reach.
</details>

<details>
<summary><b>400 on a create or update</b></summary>

Call `describe_operation` with the tool's name to get the full body schema, including required fields, allowed values and the fields of each variant. [Troubleshooting](docs/troubleshooting.md#400-on-a-create-or-update) lists rules the console enforces that the spec doesn't mention.
</details>

<details>
<summary><b>The MCP client can't connect</b></summary>

Run `uv run python main.py` in a terminal. The server logs to stderr and stays quiet on stdout, which carries the MCP protocol, so any stray output there is a bug.
</details>

There's more in [docs/troubleshooting.md](docs/troubleshooting.md) and [docs/network-playbook.md](docs/network-playbook.md). [What the API can't reach](docs/troubleshooting.md#what-the-api-cant-reach) lists the settings no tool can change.

## 🗺️ Roadmap

What's done and what's next is in [docs/roadmap.md](docs/roadmap.md). **2.3.0** moves to Network API v11.1.61: 6 new hotspot guest tools (list guests, end access, issue or revoke a personal Wi-Fi password), firewall policies that match source traffic by domain, and `voucherId` on guest authorizations. **2.3.1** hardens the client: capped `all_pages`, retries with backoff, clear messages for an offline console or a bad setting, and tool descriptions 16% smaller. **3.0.0** makes read-only the default, marks risky creates destructive, and guards forced deletes. **3.0.1** keeps Wi-Fi passphrases and guest passwords out of tool results. **3.1.0** adds `audit_network`, a read-only security review. **3.2.0** makes restarts and power-cycles show what they'd take down first, and scans dependencies for CVEs in CI. **3.3.0** reviews against three tiers: Essentials, Recommended and Hardened ([what each requires](docs/network-playbook.md#review-tiers)), and lets you accept findings on purpose. **3.4.0** adds `plan_network_setup`: a read-only, create-only plan for the segments a tier needs. **3.5.0** adds `apply_network_setup` and `undo_network_setup`. **3.6.0** adds UniFi Protect, opt-in with `UNIFI_APIS=protect`. **3.7.0** adds InnerSpace floor plans and UniFi Mobility, opt-in the same way. **3.8.0** adds `preview_change`, the API key from the macOS Keychain, and a weekly check for new UniFi API versions. **3.9.0** moves Protect to v7.4.119, adds `cloud_get_api_key_access` (Site Manager `whoami`), `clients_by_device` and `port_report`, shows the key's access and expiry in `unifi_health`, fetches the key from any password manager with `UNIFI_API_KEY_COMMAND`, and catches specs UniFi changes without a new version. **3.9.1** stops `port_report` from flagging a link as a bad cable when a UniFi device behind the switch tops out at that speed. **3.10.0** publishes the server to PyPI as `unifi-cloud-mcp` and as a Claude Code plugin, adds lean, mean and aNgRy profiles, three new playbooks (troubleshoot a client, find physical problems, check the API key), and an HTTP transport behind a token. **3.11.0** adds a demo mode, a local mode straight to the console, confirmations asked through the MCP client, four more playbooks, a container image with Kubernetes manifests, and tool descriptions that say where each ID comes from in fewer bytes. **3.11.1** reports the server's own version to MCP clients. **3.11.2** moves to Network API v11.1.65, the same API under a new version number.

> **Upgrading to 3.0.0:** if you use tools that change your network, set `UNIFI_READ_ONLY=false` in `secrets.env` or your MCP client's environment. Without it the server now starts read-only. Release notes are on the [releases page](https://github.com/ry-ops/unifi-mcp-server/releases).

## 📄 License

MIT licensed. See [LICENSE](LICENSE).

<!-- org-footer -->
---

<p align="center"><sub>Part of <a href="https://github.com/ry-ops">ry-ops</a> · building the pipes between infrastructure, automation, and observability · built by <a href="https://github.com/ry-ops">ry-ops</a></sub></p>
