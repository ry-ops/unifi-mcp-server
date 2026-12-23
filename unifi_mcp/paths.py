# unifi_mcp/paths.py: where the server finds its specs, secrets.env and state, in a git checkout or installed
# from PyPI (uvx unifi-cloud-mcp).
#
# - Specs: unifi_mcp/specs/ inside the installed package (the wheel bundles them there), else specs/ in the checkout.
# - secrets.env: UNIFI_ENV_FILE if set; else secrets.env in the checkout; else ~/.config/unifi-mcp/secrets.env
#   ($XDG_CONFIG_HOME respected). Environment variables always win over the file.
# - State (setup-runs.json): the checkout root; else ~/.local/state/unifi-mcp/ ($XDG_STATE_HOME respected).

import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
CHECKOUT = PACKAGE.parent if (PACKAGE.parent / "pyproject.toml").exists() and (PACKAGE.parent / "specs").is_dir() else None


def _xdg(var: str, default: str) -> Path:
    return Path(os.getenv(var) or Path.home() / default) / "unifi-mcp"


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config")
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state")


def spec(rel: str) -> Path:
    """A bundled spec, given as the generator names it (specs/network-v11.1.65.openapi.json)."""
    for base in (PACKAGE, CHECKOUT):
        if base and (base / rel).exists():
            return base / rel
    raise FileNotFoundError(f"{rel} isn't bundled with this install; reinstall unifi-cloud-mcp")


def env_file() -> Path:
    """The secrets.env to read (it may not exist)."""
    if os.getenv("UNIFI_ENV_FILE"):
        return Path(os.environ["UNIFI_ENV_FILE"]).expanduser()
    if CHECKOUT and (CHECKOUT / "secrets.env").exists():
        return CHECKOUT / "secrets.env"
    return CONFIG_DIR / "secrets.env"


def state_file(name: str) -> Path:
    return (CHECKOUT or STATE_DIR) / name
