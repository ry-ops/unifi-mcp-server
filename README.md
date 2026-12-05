<p align="center">
  <img src="docs/hero.svg" width="100%" alt="You ask whether anything on your network is offline; the UniFi MCP server calls api.ui.com with one key, reaches the Network API on your console through the cloud connector, and flags the laundry access point with an offer to restart it or power-cycle its PoE port.">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/tools-94-1f7cff" alt="94 tools">
  <img src="https://img.shields.io/badge/Network%20API-79%2F79%20calls-3ec7ff" alt="All 79 Network API calls">
  <img src="https://img.shields.io/badge/playbooks-5-b58cff" alt="5 prompt playbooks">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12+-3ddc84" alt="Python 3.12+"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-FastMCP-ff8a5c" alt="MCP"></a>
  <a href="https://github.com/ry-ops/unifi-mcp-server/releases"><img src="https://img.shields.io/github/v/release/ry-ops/unifi-mcp-server?color=1f7cff" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-8b96ad" alt="MIT"></a>
</p>

<p align="center"><b>Ask your UniFi network anything.</b> An MCP server that gives Claude, or any MCP client, the whole UniFi Network API, every one of its 79 calls, through UniFi's cloud at <code>api.ui.com</code>. One API key from unifi.ui.com, no VPN, no console IP.</p>

<p align="center">
  <a href="#what">What it does</a> ·
  <a href="#toolbox">Toolbox</a> ·
  <a href="#setup">Setup</a> ·
  <a href="#safety">Safety</a> ·
  <a href="#updating">New API versions</a> ·
  <a href="#layout">Layout</a> ·
  <a href="#a2a">A2A</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

---

<a id="what"></a>

## ✨ What it does

- 🌐 **Covers the whole Network API.** One tool for each of the 79 operations in the UniFi Network API v11.1.61: devices, clients, networks, Wi-Fi, firewall zones and policies, ACL rules, DNS policies, traffic matching lists, hotspot vouchers and guests, switching, VPN and WAN.
- ☁️ **Works from anywhere.** Every call goes to `api.ui.com` with your API key and reaches the console through UniFi's cloud connector. The server finds your console and site by itself.
- 🛰️ **Sees your whole account.** 9 Site Manager tools list your consoles, sites and devices, ISP metrics, and SD-WAN configs.
- 🔎 **Has shortcuts for common questions.** `get_site_status` sums up a site in one call, `search_site` finds a client or device by name, MAC or IP, `audit_network` reviews security against a tier (Essentials, Recommended or Hardened), and `describe_operation` returns the exact request schema before a create or update.
- ✅ **Tested on a real console.** All 88 API tools have been run against a UniFi Dream Machine Pro through the cloud. Write tools created, changed and deleted test objects; restart, power-cycle and guest-access tools were sent a made-up ID so nothing rebooted and no one was cut off.
- 🛡️ **Read-only until you say otherwise.** Out of the box, only the tools that read are registered. Every tool is marked read-only, write or destructive, and `UNIFI_READ_ONLY=false` turns on the ones that can change your network.

**Ask things like:**

> *"Is anything on my network offline?"*
> *"Which clients are wired right now?"*
> *"Power-cycle port 7 on the office switch."*
> *"Make 10 guest Wi-Fi vouchers that last a day."*
> *"Block the Hotspot zone from reaching the Internal zone, then show me where the rule landed."*
> *"How was my ISP's latency over the last day?"*
> *"Audit my network's security. Does it meet Recommended?"*

<a id="toolbox"></a>

## 🧰 The toolbox

<p align="center">
  <img src="docs/toolbox.svg" width="100%" alt="94 tools: 6 helpers, 79 Network API tools in 13 groups, and 9 Site Manager tools. 52 only read, 4 create something harmless, 32 can disrupt the network. 3 read-only resources, one path through api.ui.com and the cloud connector, and the change-firewall-safely playbook stepping through read, schema, confirm, act, check.">
</p>

| Group | Tools |
|---|---|
| **Helpers** (6) | `unifi_health`, `get_site_status`, `search_site`, `audit_network`, `list_operations`, `describe_operation` |
| **Network API** (79) | Every operation in the spec, named after it: `list_adopted_devices`, `execute_port_action`, `list_connected_clients`, `create_network`, `update_wifi_broadcast`, `create_firewall_policy`, `reorder_user_defined_acl_rules`, `generate_vouchers`, `list_hotspot_guests`, `list_wan_interfaces`, … |
| **Site Manager** (9) | `cloud_list_hosts`, `cloud_get_host_by_id`, `cloud_list_sites`, `cloud_list_devices`, `cloud_get_isp_metrics`, `cloud_query_isp_metrics`, `cloud_list_sd_wan_configs`, `cloud_get_sd_wan_config_by_id`, `cloud_get_sd_wan_config_status` |

The full list, with each tool's HTTP call and whether it changes anything, is in [docs/commands.md](docs/commands.md). It's generated from the specs, so it always matches the code.

**List tools** take `offset`, `limit` and a `filter` (for example `state.eq('ONLINE')` or `and(type.eq('WIRED'),name.like('pve*'))`), plus `all_pages=true` to fetch every page, up to `UNIFI_MAX_ITEMS` (1,000 by default). Past that, the result says `truncated` and how to continue. Each list tool's description names the fields it can filter on; `describe_operation` gives the functions each field allows. **`site_id` is optional** everywhere; leave it out to use the default site.

**Resources** (read-only, by URI): `unifi://health`, `unifi://sites/{site_id}/devices`, `unifi://sites/{site_id}/clients`.

**Prompt playbooks:** `check_unifi_health`, `restart_device`, `change_firewall_safely`, `guest_access`, `audit_network`.

<a id="setup"></a>

## 🚀 Setup

You need **Python 3.12+** with [`uv`](https://github.com/astral-sh/uv), and a UniFi console with remote management turned on and linked to your UniFi account.

**1. Secure the account, then get an API key.**

- **Turn on multi-factor authentication** for your UniFi account first. With remote management on, that login reaches your whole network from the internet, and so does anything holding a key it created.
- At [unifi.ui.com](https://unifi.ui.com), go to **Settings → API Keys** and choose **Create New API Key**. Use the account that owns the console: a key from another account sees no consoles.
- **Treat the key like the account's password.** A personal key reaches every console the account owns, and an organization key every console in the organization. Assume it can make any change the API allows: `UNIFI_READ_ONLY` limits what this server does, not what the key can do.
- **To rotate it:** create a new key, put it in `secrets.env`, restart the server and run `unifi_health`, then delete the old key at unifi.ui.com. Do the same right away if the key may have leaked.

**2. Install**

```bash
git clone https://github.com/ry-ops/unifi-mcp-server && cd unifi-mcp-server
uv sync
cp secrets.env.example secrets.env
```

**3. Configure.** Put your key in `secrets.env`, which is git-ignored. Environment variables work too, and win over the file.

```bash
UNIFI_API_KEY=your_api_key

# Optional
UNIFI_CONSOLE_ID=   # only needed if your account has more than one console
UNIFI_SITE_ID=      # only needed if the console has several sites and none is "default"
UNIFI_READ_ONLY=true  # the default; false turns on tools that change the network
UNIFI_TIMEOUT_S=30  # seconds, 1-600
UNIFI_MAX_ITEMS=1000  # most items all_pages returns
UNIFI_SHOW_SECRETS=false  # true shows Wi-Fi passphrases and guest passwords to the AI
UNIFI_AUDIT_ACCEPT=   # audit findings you accept on purpose, e.g. "wifi.open:Printers = can't do WPA"
```

**4. Check it**

```bash
uv run mcp dev main.py   # MCP Inspector: run unifi_health
```

**5. Connect your MCP client.** For Claude Code:

```bash
claude mcp add unifi -- uv run --directory /absolute/path/to/unifi-mcp-server python main.py
```

For Claude Desktop, add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "unifi": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/unifi-mcp-server", "python", "main.py"]
    }
  }
}
```

<a id="safety"></a>

## 🔒 Safety

<p align="center">
  <img src="docs/safety.svg" width="100%" alt="94 tool tiles: 58 that only read, 4 that create something harmless, and 32 that can disrupt the network (delete, replace, restart, or a risky create). When UNIFI_READ_ONLY is true, the default, the 36 tiles that can change the network fade out and the count drops from 94 tools to 58.">
</p>

- **Read-only by default.** Since 3.0.0 the server registers only the 58 tools that can't change anything unless `UNIFI_READ_ONLY=false` is set. A missing setting never means "may change the network", and a value that isn't true or false stops the server at startup.
- **36 tools can change your network.** 4 create things that can't cut traffic (firewall zones, DNS policies, traffic matching lists, vouchers). 32 can disrupt it: they delete, replace or restart things, end a guest's access, or create the kind of object that can cause an outage as easily as a delete (firewall policies, ACL rules, networks, Wi-Fi, adopted devices). The **playbooks** tell the AI to read first, fetch the schema, and confirm with you. Apart from forced deletes (below), the **tools themselves don't enforce confirmation**, so keep your MCP client's tool approval on.
- **Secrets stay out of the AI's context.** Since 3.0.1, Wi-Fi passphrases and Hotspot guest passwords come back as `[REDACTED]`, in results and in error messages. Send `[REDACTED]` back in `update_wifi_broadcast` and the server keeps the current password. `UNIFI_SHOW_SECRETS=true` turns this off. **Versions before 3.0.1 returned Wi-Fi passphrases** from `get_wifi_broadcast_details`; if an AI client read your Wi-Fi config with one, consider changing those passwords.
- **What does reach the AI:** names, MAC and IP addresses of clients and devices, network and firewall settings. That's what the tools are for, so use an MCP client and model provider you're comfortable sharing that with.
- **Some changes can cut the server off mid-change.** Everything goes through UniFi's cloud connector, which runs on the console. Changing the gateway's WAN, or the network the console and access points use (usually the default network), or restarting the gateway, can drop that link partway through. Nothing rolls a half-applied change back, and the AI can't reach the console to fix it. Make those changes on site or with a way back in.
- **Restarts and power-cycles show what they'd take down.** Since 3.2.0, restarting the gateway (which also cuts this server's connection) or a device others uplink through, and power-cycling a powered port on a switch others uplink through, don't run on the first call. They return the devices that would go offline and a `confirm_impact` code, and only run when that code comes back. A device with nothing behind it restarts right away.
- **Forced deletes show what they'd orphan.** `delete_network` and `delete_wifi_broadcast` with `force=true` don't delete on the first call. They return what still uses the object and a `confirm_force` code, and only delete when that code comes back. If the references change in between, the code stops working.
- **Every tool carries MCP hints** (`readOnlyHint`, `destructiveHint`, `idempotentHint`), so clients that respect them can auto-approve reads and stop on the rest.
- **`UNIFI_READ_ONLY=true`** (the default) registers only the 58 tools that can't change anything.
- **Retries are careful.** Reads are retried up to 3 times on 429, 502, 503 and 504 or a dropped connection, honoring `Retry-After`. Writes are retried only on 429, which means the request wasn't processed, so a change is never sent twice.
- **Requests only go to `api.ui.com`.** The server refuses any other host, and it encodes path values and rejects ones like `..` or `a/b`, so a crafted ID can't reach a different path behind the cloud connector.
- **Dependencies are scanned for CVEs** with `pip-audit` on every pull request and weekly, and Dependabot opens updates.
- **Never commit real keys.** `secrets.env` is git-ignored; the tracked template is `secrets.env.example`.

**How the tools were tested.** Every API tool has been run against a UniFi Dream Machine Pro through the cloud. The tools that change a network created, changed and deleted `mcp-test-*` objects, with the network and Wi-Fi created disabled. Restart, power-cycle, client and adoption actions were sent a made-up ID, so the console refused them and nothing rebooted. The 6 hotspot guest tools added in 2.3.0 were checked on Network 11.1.61: the reads returned the live guest list, and ending access, issuing and revoking a personal Wi-Fi password were sent a made-up guest ID and refused with 404.

<p align="center">
  <img src="docs/live-test.svg" width="100%" alt="A replay of the live test of all 32 tools that change a network, on a UniFi Dream Machine Pro running Network 11.0.83. Each create adds an mcp-test object to the site map; updates follow; restart, power-cycle, client, adopt and unadopt actions are sent to an unknown ID and refused with 404 while every real device stays online; the deletes remove every test object. 32 of 32 passed and nothing was left behind.">
</p>

<a id="updating"></a>

## 🔄 When UniFi ships a new API version

The tools are generated from the OpenAPI specs in [`specs/`](specs), copied unchanged from [developer.ui.com](https://developer.ui.com/llms.txt).

1. Download the new `openapi.json` into `specs/` as `<api>-v<version>.openapi.json` and point `SPECS` in [`scripts/generate_tools.py`](scripts/generate_tools.py) at it. That list is the only place spec files are named; the version comes from the spec itself.
2. Run `python3 scripts/generate_tools.py`. It rewrites `unifi_mcp/tools.py`, `docs/commands.md` and `docs/safety.svg`.
3. Run `uv run python -m unittest discover -s tests`. The tests fail if any operation in the spec lacks a tool, a tool sends the wrong request, or the counts and versions in this README or `docs/agent-card.json` no longer match the tools. `docs/toolbox.svg` is drawn by hand; update its counts too.

CI runs the same tests and checks that the generated files match the specs.

<a id="layout"></a>

## 📁 Project layout

| Path | What's in it |
|---|---|
| `main.py` | The MCP server: registers the tools, helpers, resources and playbooks |
| `unifi_mcp/client.py` | HTTP client for `api.ui.com`: auth, console and site discovery, pagination, path checks |
| `unifi_mcp/tools.py` | One function per API operation, **generated**; don't edit by hand |
| `specs/` | The OpenAPI specs the tools are generated from |
| `scripts/generate_tools.py` | Generates `unifi_mcp/tools.py`, `docs/commands.md` and `docs/safety.svg` from `specs/` |
| `tests/` | Offline tests, no network or key needed |
| `docs/` | Command reference, playbook, troubleshooting, roadmap, agent card, README images, social preview |

<a id="a2a"></a>

## 🤝 Agent-to-agent (A2A)

[`docs/agent-card.json`](docs/agent-card.json) describes this server to other agents: 9 skills (site health, devices, clients, networks and Wi-Fi, security policy, hotspot, switching and reference data, the cloud account, and API discovery), the tools and playbooks behind each, how to authenticate, and which tools need confirmation.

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

The key is wrong, revoked, or has a stray space. Make a new one at unifi.ui.com.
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

What's done and what's next is in [docs/roadmap.md](docs/roadmap.md). **2.3.0** moves to Network API v11.1.61: 6 new hotspot guest tools (list guests, end access, issue or revoke a personal Wi-Fi password), firewall policies that match source traffic by domain, and `voucherId` on guest authorizations. **2.3.1** hardens the client: capped `all_pages`, retries with backoff, clear messages for an offline console or a bad setting, and tool descriptions 16% smaller. **3.0.0** makes read-only the default, marks risky creates destructive, and guards forced deletes. **3.0.1** keeps Wi-Fi passphrases and guest passwords out of tool results. **3.1.0** adds `audit_network`, a read-only security review. **3.2.0** makes restarts and power-cycles show what they'd take down first, and scans dependencies for CVEs in CI. **3.3.0** reviews against three tiers: Essentials, Recommended and Hardened ([what each requires](docs/network-playbook.md#review-tiers)), and lets you accept findings on purpose.

> **Upgrading to 3.0.0:** if you use tools that change your network, set `UNIFI_READ_ONLY=false` in `secrets.env` or your MCP client's environment. Without it the server now starts read-only. Release notes are on the [releases page](https://github.com/ry-ops/unifi-mcp-server/releases).

## 🙏 Credits

This project started as a fork of [**zcking/mcp-server-unifi**](https://github.com/zcking/mcp-server-unifi) by Zachary King. Version 2.0 rebuilt it around the cloud connector and the full Network API. MIT licensed. See [LICENSE](LICENSE).

<!-- org-footer -->
---

<p align="center"><sub>Part of <a href="https://github.com/ry-ops">ry-ops</a> · building the pipes between infrastructure, automation, and observability · built by <a href="https://github.com/ry-ops">ry-ops</a></sub></p>
