#!/usr/bin/env python3
"""Compare the APIs on developer.ui.com with the specs in specs/.

    python3 scripts/check_api_versions.py            # fetch llms.txt and the published specs
    python3 scripts/check_api_versions.py FILE       # read a saved llms.txt; skip the in-place check

Prints a JSON list and exits 0 either way; the weekly workflow opens an issue for each entry. Two kinds:
- "newer": llms.txt links a higher version than the bundled spec.
- "changed": the spec published under the bundled version differs from ours. UniFi sometimes edits a spec
  without changing its version (Site Manager v1.0.0 gained GET /v1/whoami this way), so a version
  comparison alone misses it.
"""
import hashlib, json, re, sys, urllib.request
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.generate_tools import SPECS, spec_version  # noqa: E402

LLMS = "https://developer.ui.com/llms.txt"
LINK = re.compile(r"https://developer\.ui\.com/([a-z-]+)/v(\d+(?:\.\d+)*)/")
AGENT = {"User-Agent": "unifi-mcp-server version check"}


def as_tuple(version: str) -> tuple:
    return tuple(int(p) for p in version.split("."))


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=60) as r:
        return r.read()


def digest(spec: dict) -> str:
    """Hash of the spec's content, so key order and whitespace don't count as a change."""
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def spec_url(slug: str, version: str) -> str:
    return f"https://developer.ui.com/{slug}/v{version}/openapi.json"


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
            out.append({"kind": "newer", "api": e["api"], "title": e["title"], "have": have, "available": there,
                        "spec": spec_url(e["slug"], there)})
    return out


def changed(get: Callable[[str], bytes] = fetch, skip: frozenset = frozenset()) -> list:
    """APIs whose published spec, at the version we bundle, differs from the bundled file."""
    out = []
    for e in SPECS:
        if e["api"] in skip:
            continue
        version = spec_version(e)
        url = spec_url(e["slug"], version)
        try:
            published = json.loads(get(url))
        except Exception as err:  # a missing old version is not a change; say so and move on
            print(f"could not read {url}: {err}", file=sys.stderr)
            continue
        if digest(published) != digest(json.loads((ROOT / e["file"]).read_text())):
            out.append({"kind": "changed", "api": e["api"], "title": e["title"], "have": version,
                        "available": version, "spec": url})
    return out


def check(text: str, get: Optional[Callable[[str], bytes]] = fetch) -> list:
    found = newer(text)
    if get is not None:
        found += changed(get, skip=frozenset(n["api"] for n in found))
    return found


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(check(Path(sys.argv[1]).read_text(), get=None), indent=2))
    else:
        print(json.dumps(check(fetch(LLMS).decode()), indent=2))
