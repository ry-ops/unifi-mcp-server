#!/usr/bin/env python3
"""Compare the API versions on developer.ui.com/llms.txt with the specs in specs/.

    python3 scripts/check_api_versions.py            # fetch llms.txt
    python3 scripts/check_api_versions.py FILE       # read a saved copy

Prints a JSON list of APIs with a newer version, and exits 0 either way; the weekly workflow opens an issue for each.
"""
import json, re, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.generate_tools import SPECS, spec_version  # noqa: E402

LLMS = "https://developer.ui.com/llms.txt"
LINK = re.compile(r"https://developer\.ui\.com/([a-z-]+)/v(\d+(?:\.\d+)*)/")


def as_tuple(version: str) -> tuple:
    return tuple(int(p) for p in version.split("."))


def newest(text: str) -> dict:
    """The highest version linked for each API slug."""
    found: dict = {}
    for slug, version in LINK.findall(text):
        if slug not in found or as_tuple(version) > as_tuple(found[slug]):
            found[slug] = version
    return found


def newer(text: str) -> list:
    latest = newest(text)
    out = []
    for e in SPECS:
        have, there = spec_version(e), latest.get(e["slug"])
        if there and as_tuple(there) > as_tuple(have):
            out.append({"api": e["api"], "title": e["title"], "have": have, "available": there,
                        "spec": f"https://developer.ui.com/{e['slug']}/v{there}/openapi.json"})
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1:
        text = Path(sys.argv[1]).read_text()
    else:
        req = urllib.request.Request(LLMS, headers={"User-Agent": "unifi-mcp-server version check"})
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode()
    print(json.dumps(newer(text), indent=2))
