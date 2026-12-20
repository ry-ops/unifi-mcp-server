# Contributing

Thanks for helping. Issues, ideas and pull requests are all welcome.

## Before you start

- **Bugs and ideas:** open an issue with the templates. For a bug, say which tool, what you asked, what happened, and the version (`unifi_health` shows it, or `pip show unifi-cloud-mcp`).
- **Security problems:** report them privately; see [SECURITY.md](SECURITY.md).
- **Never paste a real API key, Wi-Fi password or console ID** in an issue, a test or a commit.

## Set up

```bash
git clone https://github.com/ry-ops/unifi-mcp-server.git
cd unifi-mcp-server
uv sync
uv run python -m unittest discover -s tests   # offline: no network, no API key
```

To try it against your own console, copy `secrets.env.example` to `secrets.env`, add a key, and run `uv run python main.py` from your MCP client. Leave `UNIFI_READ_ONLY=true` unless you're testing a write.

## How the project fits together

- **The API tools are generated** from UniFi's OpenAPI specs in `specs/` by `scripts/generate_tools.py`. Don't edit `unifi_mcp/tools.py`, `docs/commands.md`, `docs/safety.svg` or the README's tool list by hand: change the generator and run it. Tests fail if a generated file is out of date.
- **Playbooks before helpers.** If a question can be answered by chaining existing tools, write or improve a playbook (`PROMPTS` in `unifi_mcp/server.py`) rather than adding a tool: every tool costs context on every turn, a playbook only when used. Then run `uv run python scripts/generate_skills.py`, which writes the Claude Code plugin's skills from the playbooks.
- **New UniFi API version:** see [When UniFi ships a new API version](README.md#updating).
- **The site** at ry-ops.github.io/unifi-mcp-server is built from the README and the tool registry by `site/build.py`.

## Pull requests

- Keep each pull request to one change, with tests. `uv run python -m unittest discover -s tests` must pass.
- Mark any new tool's safety honestly: read-only, write, or destructive (anything that can cut traffic or lock someone out).
- Update the README and `docs/roadmap.md` when behaviour changes, and add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- `main` requires signed commits and linear history; pull requests are squash-merged.

By contributing you agree that your work is released under the [MIT License](LICENSE) and that you'll follow the [Code of Conduct](CODE_OF_CONDUCT.md).
