# 🔧 UniFi MCP Server: troubleshooting

By default every request goes to `https://api.ui.com` with one API key, and Network API calls reach your console through UniFi's cloud connector: no console IP, port or username/password. Since 3.11.0, local mode (`UNIFI_LOCAL_URL`) talks to the console on your LAN instead, and demo mode (`UNIFI_DEMO=true`) answers from a made-up network; each has its own entries below. `unifi_health` says which mode is on.

## Start here

Ask your assistant to run **`unifi_health`**. It reports:

- the consoles your key can see,
- the console and default site the server picked,
- the Network application version on the console,
- or the exact error, if any step fails.

From a terminal, the same checks with `curl`:

```bash
# 1. Does the key work, and which consoles can it see?
curl -s -H "X-API-KEY: $UNIFI_API_KEY" https://api.ui.com/v1/hosts

# 2. Can the cloud connector reach the console's Network app?
curl -s -H "X-API-KEY: $UNIFI_API_KEY" \
  "https://api.ui.com/v1/connector/consoles/$CONSOLE_ID/proxy/network/integration/v1/sites"
```

## Common problems

### 401 Unauthorized
The key is wrong, revoked, expired, or has a stray space or quote. The error names where the key came from: `UNIFI_API_KEY` (environment or `secrets.env`, which wins), `UNIFI_API_KEY_COMMAND`, or the macOS Keychain, so replace that one. A stale `UNIFI_API_KEY` left in `secrets.env` hides a newer key in your password manager or the Keychain. Create a new one at [unifi.ui.com](https://unifi.ui.com) under **Settings → API Keys** and put it in `secrets.env` as `UNIFI_API_KEY=...`.

### "UNIFI_API_KEY_COMMAND exited with ..." or "didn't finish"
The server runs the command once at startup, without a shell, and stops if it fails. Run the same command in a terminal: it must print only the key. A locked password manager is the usual cause; unlock it, or raise `UNIFI_API_KEY_COMMAND_TIMEOUT_S` so there's time to approve a prompt. For pipes or `~`, wrap it: `sh -c '...'`.

### "No consoles on this UniFi account"
The key is valid (no 401) but `/v1/hosts` comes back empty. Usually:

1. **The key belongs to a different account or organization** than the console. Create it while signed in as the console's owner.
2. **The console isn't linked to the cloud.** In the console's settings, turn on remote management and sign in with that account.
3. **The console was just set up or re-adopted.** It can take a few minutes to appear.

### "Several consoles found" / "Several sites found"
The server only guesses when there's exactly one console, and exactly one site or a site whose internal name is `default`. Set `UNIFI_CONSOLE_ID` or `UNIFI_SITE_ID` to one of the IDs in the error, or pass `site_id` to a tool.

### 404 with `api.resource-not-found`
The endpoint exists but the ID doesn't. List the collection first (for example `list_adopted_devices`) and use an `id` from it. Network API IDs are UUIDs, not MAC addresses.

### 400 on a create or update
The body doesn't match the schema. Call **`describe_operation`** with the tool name (for example `create_firewall_policy`) to get the full schema with required fields and allowed values. Many bodies use a field such as `type`, `management` or `action` to pick a variant; the fields each variant adds are listed under `variants`.

The console also checks rules the spec doesn't spell out. These came up in live testing on Network 11.0.83:

| Error code or message | Fix |
|---|---|
| `api.network.validation.missing-zone-id` | `create_network` needs `zoneId` (for example the Internal zone's ID from `list_firewall_zones`), although the spec marks it optional. |
| "WPA security combined with standard WiFi requires fast roaming setting" | Set `securityConfiguration.fastRoamingEnabled` on a `STANDARD` Wi-Fi with WPA security. |
| "band steering setting requires broadcasting on multiple bands" | Leave out `bandSteeringEnabled`, or list more than one band in `broadcastingFrequenciesGHz`. |
| `api.wifi-broadcast.validation.too-many-wifi-broadcasts` | An access point already broadcasts as many Wi-Fi networks as it can. Use `broadcastingDeviceFilter` to put the new one on access points that have room, or remove one. |

Network API v11.1.61 spells out a few more rules for firewall policies:

- **External destination zone:** `matchOpposite` on a network filter isn't supported. To match networks there, use the WAN and VPN client network IDs listed in that zone's `networkIds` (`get_firewall_zone`).
- **Domain filters** (source `DOMAIN`, new in v11.1.61, and destination): at most 10,000 domains, compared case-insensitively, so entries that differ only in case are rejected as duplicates.

### 409 from `issue_personal_wifi_password`
No password can be issued right now, for example because personal Wi-Fi passwords aren't turned on for the guest's Hotspot. The tool's description lists the cases.

### 400 on a list with `filter`
Check the syntax: `name.like('U*')`, `state.eq('ONLINE')`, `and(type.eq('WIRED'),name.like('pve*'))`. Each list tool's description lists the fields it can filter on and the functions each field allows.

### Timeouts
The cloud connector adds a round trip, and it ends any request to the console that takes longer than **25 seconds**. Raising `UNIFI_TIMEOUT_S` (default 30, 1 to 600) past that only helps Site Manager calls. For a slow Network call, fetch less: a `filter`, a smaller `limit`, or no `all_pages`. The connector also caps responses at 10 MB and each console at 100 requests a minute. The server won't start with a `UNIFI_TIMEOUT_S` that isn't a whole number in range, and says so on stderr.

### "The cloud connector couldn't reach the console"
The connector answered 502, 503 or 504 four times in a row (reads are retried 3 times with backoff). The console is offline, rebooting, or has lost its internet link. `cloud_list_hosts` and unifi.ui.com show its state. Writes aren't retried on these errors, because the change may have reached the console; read the object back before trying again.

### "Rate limited by api.ui.com (429)"
Every request is retried up to 3 times, waiting as long as `Retry-After` says (at most 30 seconds). If it still fails, wait a minute, or fetch less: a `filter`, smaller pages, or no `all_pages`.

### A list says `truncated`
`all_pages=true` stops at `UNIFI_MAX_ITEMS` (1,000 by default) so one call can't flood the AI's context. `totalCount` is still the real total. Add a `filter`, call again with the `offset` in the note (Site Manager tools hand back a `nextToken`), or raise `UNIFI_MAX_ITEMS`. `get_site_status` and `search_site` aren't capped, since they return a summary or only the matches.

### "Not deleted. force=true would delete ..."
`delete_network` and `delete_wifi_broadcast` don't delete on the first `force=true` call. The error lists what still uses the object and gives a `confirm_force` code. Show the list to the user; if they agree, call again with the same arguments plus that code. If the references change in between, the code stops matching and you get a fresh list.

### "Not done. Restarting ... takes down ..." or "Port ... is powering a device"
Since 3.2.0, restarting the gateway or a device other devices uplink through, and power-cycling a powered PoE port on a switch other devices uplink through, need confirming. The message lists what would go offline (and, for a port, the devices it could be powering: the API reports each device's uplink but not which port it's on) and gives a `confirm_impact` code. Show the list to the user; if they agree, call again with the same arguments plus that code. If the topology changes in between, you get a fresh code. "Couldn't read the device topology" means the check itself failed, so nothing was sent.

### "UniFi Protect isn't running on this console"
`UNIFI_APIS=protect` is set, but the console answers 404 for the Protect API's `/v1/meta/info`. Protect isn't installed or started on the console the server picked (check `UNIFI_CONSOLE_ID` if you have several). Without Protect, leave `protect` out of `UNIFI_APIS`.

### "The API key can't use UniFi InnerSpace (403)" or Mobility
InnerSpace and Mobility check the key's scope. A key made before you used them, or without their scope, gets 403 "insufficient permissions". Create a key at unifi.ui.com that includes the InnerSpace or Mobility scope (Mobility's update tools need `write:mobility` and workspace Admin), or remove the app from `UNIFI_APIS`.

### collect_protect_events returned nothing
It only hears what happens while it listens (up to 60 seconds). The Protect API keeps no event history, so older motion or rings are only in the UniFi Protect app.

### "Not applied: plan_code doesn't match"
The site changed since `plan_network_setup` ran (a network or VLAN appeared, a name got taken), or the tier differs. The error lists the current plan and its code; show it to the user before applying.

### "Stopped at step N of M"
`apply_network_setup` stops at the first error and lists what it created. Fix the cause, or call `undo_network_setup` with the `run_id` in the message to remove what was made. Network 11.1.61 answers 500 to creating a network in the Hotspot zone, which is why setup gives Guest a zone of its own.

### undo_network_setup says "run undo again"
The console couldn't answer a lookup or a delete (it sometimes fails briefly right after a related delete). Nothing was assumed: call `undo_network_setup` again with the same `run_id`.

### "force=true needs the list of what uses network ..."
The console couldn't return the network's references. On Network 11.1.61 `get_network_references` answers 500 for some networks (seen on the default network and one VLAN). The guard won't force a delete it can't check. Delete without `force` to let the console check references itself, or remove what uses the network first.

### A password shows as `[REDACTED]`
Tool results hide Wi-Fi passphrases and Hotspot guest passwords (3.0.1), because whatever a tool returns goes to the AI. To change something else on a Wi-Fi broadcast, send the object back with `[REDACTED]` left in place: `update_wifi_broadcast` swaps in the current password before it saves. To set a new password, put the new value in its place. If you need the AI to see the real values, set `UNIFI_SHOW_SECRETS=true` and restart the server.

### "... can't take [REDACTED]" or "matches 0 current entries"
A create has no current password to keep, so it needs the real value. On an update, a pre-shared key entry with `[REDACTED]` is matched to the current entry with the same network; if you changed its network or added a new entry, give the real passphrase for it.

### Local mode: "the console's certificate didn't pass"

The console's certificate is self-signed, or it changed (a reset or a new certificate). Read its fingerprint again with the `openssl` command in the README's [Local mode](../README.md#local-mode) section, and put it in `UNIFI_LOCAL_CERT_SHA256`. If it changed and you didn't change anything, find out why before pinning the new one.

### Local mode: 401 from the console

The key isn't one the console made. Local mode needs a key from UniFi Network > Settings > Control Plane > Integrations; keys from unifi.ui.com only work in the cloud.

### Local mode: "refusing request outside ..."

A Site Manager or Mobility call was attempted; they live at api.ui.com. Unset `UNIFI_LOCAL_URL` to use them.

### Demo mode: "Not in the demo network"

`UNIFI_DEMO=true` answers from a made-up network, which has no object with that ID. Use an ID from one of its lists, or unset `UNIFI_DEMO` to reach your own network.

## MCP client problems

### "Server disconnected" right after start
Run the server by hand and read stderr:

```bash
uvx unifi-cloud-mcp                                            # installed from PyPI
uv run --directory /path/to/unifi-mcp-server python main.py    # from a checkout
```

The server writes its logs to **stderr** and nothing to stdout, because stdout carries the MCP protocol. Before 2.0, startup messages with emoji went to stdout; that broke the protocol and crashed on Windows consoles using code page cp1252 ([#39](https://github.com/ry-ops/unifi-mcp-server/issues/39)).

### The server can't find `secrets.env`
It reads the file named by `UNIFI_ENV_FILE` if that's set. Otherwise, run from a checkout, it reads `secrets.env` in the checkout, wherever the client starts it; installed with `uvx` or `pip`, it reads `~/.config/unifi-mcp/secrets.env` (or `$XDG_CONFIG_HOME/unifi-mcp/secrets.env`). The startup log and a missing-key error name the file it looked for. Environment variables set by the client win over the file.

### Some tools are missing
`unifi_health` shows the `profile` and `read_only` in use. `lean` keeps only the essentials; `UNIFI_PROFILE=mean` loads every Network and Site Manager call, and `angry` adds Protect, InnerSpace and Mobility. Tools that change the network need `UNIFI_READ_ONLY=false` in every profile. A playbook only appears when the profile has every tool it names.

### The Claude Code plugin doesn't start
The plugin runs `uvx unifi-cloud-mcp@latest`, so `uv` must be on your `PATH`. Run `/mcp` in Claude Code to see the server's status and its stderr. To change the key, profile or read-only setting, run `/plugin`, choose the plugin and configure it again.

### HTTP transport: 401 or 421
A **401** means the request had no `Authorization: Bearer <token>` header, or the wrong token. A **421** means the Host header isn't allowed: the server accepts localhost and its listening address; add the name clients use, such as a Tailscale name, with `UNIFI_MCP_ALLOWED_HOSTS=name:*`. The server won't start at all without `UNIFI_MCP_AUTH_TOKEN` of 32+ characters.

### What the API can't reach
The UniFi Network API (v11.1.61) has no endpoint for these, so no tool can read or change them. Use the UniFi app or the console's web UI:

- **Switching:** IGMP snooping and querier, STP and port modes (Edge, Infrastructure), BPDU guard, loop protection, port profiles, a port's native and tagged VLANs, and port names. For ports the API can only power-cycle PoE.
- **Gateway:** port forwarding, static and policy-based routes, UPnP, IDS/IPS (threat management), SafeOps.
- **Network:** DHCP reservations (fixed IPs), the management VLAN.
- **Clients and devices:** blocking or kicking a client (guest access can be ended), locating a device, firmware upgrades (the API only says whether one is waiting), speed tests.
- **Console:** backups, admins and users.

Wi-Fi private pre-shared keys (PPSK) *are* reachable: they're the `presharedKeys` of a WPA2 broadcast.

### A tool you expected is missing
- **Read-only is the default since 3.0.0.** The 36 tools that can change things are only registered with `UNIFI_READ_ONLY=false`. `unifi_health` says which mode the server is in. Restart the server after changing it.
- Tools from before 2.0 (`block_client`, `kick_client`, `locate_device`, `list_hosts`, `wlan_set_enabled_legacy`, Protect and Access tools) were removed. They called the local console or endpoints that aren't in the Network API. See the table below for replacements.

| Old tool | Use instead |
|---|---|
| `get_system_status`, `get_quick_status`, `get_device_health`, `get_client_activity` | `get_site_status` |
| `list_hosts`, `list_active_clients` | `list_connected_clients`, `list_adopted_devices` |
| `find_device_by_mac`, `find_host_everywhere` | `search_site` |
| `list_hosts_cloud`, `discover_sites` | `cloud_list_hosts`, `list_local_sites` |
| `wlan_set_enabled_legacy` | `get_wifi_broadcast_details` then `update_wifi_broadcast` with `enabled` changed |
| `locate_device` | not in the Network API; `execute_adopted_device_action` supports `RESTART` |
| `block_client`, `kick_client` | not in the Network API; use firewall or ACL rules, or `UNAUTHORIZE_GUEST_ACCESS` for guests |
| `debug_api_connectivity`, `debug_registry` | `unifi_health`, `list_operations` |

## Still stuck?
Open an [issue](https://github.com/ry-ops/unifi-mcp-server/issues) with the `unifi_health` output, with your key and console ID removed.
