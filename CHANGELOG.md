# Changelog

All notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Full notes for each version are on the [releases page](https://github.com/ry-ops/unifi-mcp-server/releases).

## [Unreleased]

### Changed
- UniFi Protect API v7.4.120 (was v7.4.119). The spec is identical to v7.4.119's, so every Protect tool is unchanged.

## [3.11.2] - 2026-12-22

### Changed
- UniFi Network API v11.1.65 (was v11.1.61). The spec is the same apart from its version number, so every tool is unchanged.

## [3.11.1] - 2026-12-20

### Fixed
- The server now tells MCP clients its own version when they connect (it reported the MCP library's, 1.30.0) and links its website. `unifi_health` shows the version too.

## [3.11.0] - 2026-12-20

### Added
- **Local mode.** `UNIFI_LOCAL_URL=https://<console>` sends the Network, Protect and InnerSpace tools to the console on the LAN (the specs' "Local Console" server) instead of the cloud connector. It needs a key made on the console; pin its self-signed certificate with `UNIFI_LOCAL_CERT_SHA256`, or give `UNIFI_LOCAL_CA_BUNDLE`. Site Manager and Mobility are cloud-only and aren't loaded. `unifi_health` reports the mode and how TLS is checked.
- **Demo mode.** `UNIFI_DEMO=true` answers every call from a made-up home network (`unifi_mcp/demo.py`): no account, no key, no traffic, always read-only. It has problems planted for the helpers to find, so `get_site_status`, `port_report`, `audit_network` and the playbooks show what they do. Glama's sandbox, screenshots and contributors without UniFi gear can use it.
- **Confirmations through the client.** When a forced delete, restart or power-cycle needs a yes, a client that supports MCP elicitation asks the user in its own dialog; a no or a cancel changes nothing. Other clients get the `confirm_force` / `confirm_impact` code as before, and a wrong code is never rescued by asking.
- **Playbooks:** `report_internet_outages` (ISP metrics grouped into incidents, with a timeline for the ISP), `whats_new` (devices waiting for adoption, new devices, clients that joined today), `monthly_review` (firmware, audit gaps, stale firewall rules, VPNs, vouchers, key expiry, outages) and, with Protect, `troubleshoot_camera` (its port, PoE power, cable or access point). Each is also a Claude Code skill.
- **Container image** `ghcr.io/ry-ops/unifi-mcp-server` (amd64, arm64), built and smoke-tested on every change and pushed with a provenance attestation on each release; non-root, no secrets in the image. `deploy/kubernetes/` runs it in a cluster over HTTP with a token: read-only, non-root, read-only root filesystem, a NetworkPolicy.
- **Progress.** `all_pages` fetches send MCP progress notifications between pages when the client asks for them.

### Changed
- API tools run in a worker thread, so one slow console call doesn't hold up other requests over the HTTP transport.
- **Tool descriptions say more in fewer bytes.** Every ID argument names the call that lists it (`switch_stack_id`: "Switch stack ID; from list_switch_stacks"), every GET names the fields it returns, list calls name their one-item call, and tools that are easy to confuse say when to use the other. Pydantic's per-argument `title` is dropped from the schemas, so every profile is smaller than before (mean, read-only: 66 KB).

### Security
- OpenSSF Scorecard runs weekly and on every push to main, publishes the README badge, and reports findings in the Security tab.

## [3.10.0] - 2026-12-20

### Added
- **One-command install.** Published to PyPI as `unifi-cloud-mcp`: `uvx unifi-cloud-mcp`. The specs ship inside the package; settings come from the environment or `~/.config/unifi-mcp/secrets.env`.
- **Claude Code plugin.** `/plugin marketplace add ry-ops/unifi-mcp-server`, then `/plugin install unifi-cloud@ry-ops`. It asks for the API key (stored in Claude Code's credential store) or a command that prints it, a profile, and read-only mode, and ships the playbooks as skills.
- **Profiles:** `UNIFI_PROFILE=lean` (the essentials, about 26 tools, small context), `mean` (every Network and Site Manager tool, the default) or `angry` (every API, Protect, InnerSpace and Mobility included). Writes stay off until `UNIFI_READ_ONLY=false`.
- **Playbooks:** `troubleshoot_client`, `find_physical_problems` and `check_api_key`; `check_unifi_health` passes on key warnings. A playbook loads only when its profile has every tool it names.
- **HTTP transport.** `UNIFI_MCP_TRANSPORT=http` serves MCP at `/mcp` for clients on other machines. It needs `UNIFI_MCP_AUTH_TOKEN` (32+ characters), checks Host headers, and listens on 127.0.0.1 unless told otherwise.
- MCP Registry entry (`server.json`, `io.github.ry-ops/unifi-mcp-server`) and a release workflow that publishes to PyPI and the registry from a tag.
- CONTRIBUTING, Code of Conduct, SECURITY policy, issue and pull request templates, and this changelog.

### Changed
- The server moved into the package (`unifi_mcp/server.py`); `main.py` still runs it from a checkout, so existing MCP client configs keep working.
- An unexpanded `${...}` placeholder in a `UNIFI_*` setting counts as unset, and so does an empty API key or key command.
- LICENSE is the plain MIT text, so GitHub detects it.

## [3.9.1] - 2026-12-20

Not published on its own; included in 3.10.0.

### Fixed
- `port_report` no longer flags a link as a likely bad cable when a UniFi device behind the switch tops out at that speed (a USP PDU Pro's 100 Mbps port); it lists it under `expected_slow_links`.

## [3.9.0] - 2026-12-20

### Added
- Protect API v7.4.119, and Site Manager's `GET /v1/whoami` as `cloud_get_api_key_access`.
- `unifi_health` shows the key's type, expiry, scopes and reach, with warnings.
- `clients_by_device` and `port_report`.
- `UNIFI_API_KEY_COMMAND`: the key from any password manager's CLI.
- The weekly check also catches specs UniFi changes without a new version.

## [3.8.0] - 2026-12-05

Includes 3.4.0 through 3.7.0.

### Added
- `plan_network_setup`, `apply_network_setup` and `undo_network_setup`: create-only setup by tier, with undo.
- UniFi Protect (`UNIFI_APIS=protect`), InnerSpace and Mobility, opt-in.
- `preview_change`, the API key from the macOS Keychain, and a weekly check for new UniFi API versions.

## [3.3.0] - 2026-12-05

Includes 3.2.0.

### Added
- `audit_network` reviews against a tier: Essentials, Recommended or Hardened; findings can be accepted on purpose.
- Restarts and power-cycles show what they'd take down first; dependency CVE scan in CI.

## [3.1.0] - 2026-12-05

### Added
- `audit_network`, a read-only security review, and a playbook of the same name.

## [3.0.1] - 2026-12-05

### Security
- Wi-Fi passphrases, pre-shared keys and guest passwords come back as `[REDACTED]` in every tool result. Earlier versions returned Wi-Fi passphrases in plain text.

## [3.0.0] - 2026-12-05

### Changed
- **Breaking:** read-only by default. Set `UNIFI_READ_ONLY=false` to use tools that change your network.
- Risky creates (firewall policies, networks, Wi-Fi, adoption) are marked destructive.

## [2.3.1] - 2026-12-05

### Changed
- A sturdier client: capped `all_pages`, retries with backoff, clear messages for an offline console or a bad setting, smaller tool descriptions.

## [2.3.0] - 2026-12-05

### Added
- UniFi Network API v11.1.61: 6 hotspot guest tools, firewall policies that match source traffic by domain.

## [2.2.0] - 2026-11-21

### Changed
- UniFi Network API v11.0.97.

## [2.1.0] - 2026-10-10

### Changed
- Every tool run against a real console; a leaner project.

## [2.0.0] - 2026-10-09

### Changed
- Rebuilt as a cloud-only server covering every call in the UniFi Network API.

## [1.0.0.1] - 2026-02-03

- Initial release.

[Unreleased]: https://github.com/ry-ops/unifi-mcp-server/compare/v3.11.2...HEAD
[3.11.2]: https://github.com/ry-ops/unifi-mcp-server/compare/v3.11.1...v3.11.2
[3.11.1]: https://github.com/ry-ops/unifi-mcp-server/compare/v3.11.0...v3.11.1
[3.11.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.11.0
[3.10.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.10.0
[3.9.1]: https://github.com/ry-ops/unifi-mcp-server/compare/v3.9.0...v3.10.0
[3.9.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.9.0
[3.8.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.8.0
[3.3.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.3.0
[3.1.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.1.0
[3.0.1]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.0.1
[3.0.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v3.0.0
[2.3.1]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v2.3.1
[2.3.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v2.3.0
[2.2.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v2.2.0
[2.1.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v2.1.0
[2.0.0]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v2.0.0
[1.0.0.1]: https://github.com/ry-ops/unifi-mcp-server/releases/tag/v1.0.0.1
