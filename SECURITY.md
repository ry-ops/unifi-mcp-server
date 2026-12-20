# Security policy

## Reporting a vulnerability

Please report security problems **privately**, through this repository's [private security report form](https://github.com/ry-ops/unifi-mcp-server/security/advisories/new) (Security tab → Report a vulnerability), not in a public issue. You'll get a reply within a few days, and credit in the release notes if you'd like it.

Never include a real UniFi API key, a Wi-Fi password or a console ID in a report; describe the problem with placeholders.

## Supported versions

Fixes go into the latest release. Upgrade with `uvx unifi-cloud-mcp@latest`, `/plugin marketplace update ry-ops`, or `git pull` in a checkout.

## What the server does to stay safe

- **Read-only by default.** Tools that can change your network are only loaded with `UNIFI_READ_ONLY=false`.
- **Secrets stay out of the AI's context.** Wi-Fi passphrases, pre-shared keys and guest passwords come back as `[REDACTED]`.
- **One host.** Requests go only to `https://api.ui.com`, with your key in the `X-API-KEY` header.
- **Risky calls are guarded.** Restarts and power-cycles that would take other devices down return the impact and wait for a confirm code; forced deletes show what they'd orphan.
- **The HTTP transport is off by default**, and with it on, every request needs a bearer token of 32+ characters and a known Host header.
- **Dependencies are scanned** for known vulnerabilities on every pull request and weekly.

The README's [Safety](README.md#safety) section has the details.
