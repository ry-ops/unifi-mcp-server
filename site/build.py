"""Build the GitHub Pages site: python3 site/build.py [OUTDIR] (default: _site).

Standard library only, so it runs before `uv sync` and needs no API key. It writes:

- index.html, the landing page. Its words come from README.md (summary, what it does, the example
  asks, setup, safety, how the tools were tested, new API versions, roadmap, troubleshooting) and
  docs/network-playbook.md (review tiers); its numbers and tool names come from the registry in
  scripts/generate_tools.py, so the site can't drift from the code. The build fails if a heading,
  bullet or tool it reads goes missing.
- tools/index.html: every tool (194 with every optional API), searchable, with its HTTP call and
  a link to UniFi's own API docs.
- One JSON-LD @graph per page, llms.txt, llms-full.txt, tools.json, agent-card.json (a copy of
  docs/agent-card.json), sitemap.xml, robots.txt, 404.html, the ry-ops mark as favicon and the
  social card (site/og.png).

python3 site/build.py --og redraws site/og.png from site/art.py (needs rsvg-convert) and stamps
site/og.json with the counts it shows; tests/test_site.py fails when the stamp is out of date.
.github/workflows/pages.yml runs the build and deploys it. site/PLAYBOOK.md says how the site is
put together and what each new ry-ops site must match.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (ROOT / "scripts", HERE):
    sys.path.insert(0, str(_p))

import art  # noqa: E402
import generate_tools as G  # noqa: E402

SITE = "https://ry-ops.github.io/unifi-mcp-server/"
REPO = "https://github.com/ry-ops/unifi-mcp-server"
BLOB = REPO + "/blob/main/"
RAW = "https://raw.githubusercontent.com/ry-ops/unifi-mcp-server/main/"
UPSTREAM = "https://github.com/zcking/mcp-server-unifi"
NAME = "unifi-mcp-server"
SLUG = "ry-ops/unifi-mcp-server"
BRAND = "ry-ops"
BRAND_URL = "https://ry-ops.dev"
TITLE = "unifi-mcp-server: ask your UniFi network anything, via api.ui.com or your LAN"
STAR = art.STAR

# README anchors that have a home on this page; any other #anchor links to the README.
ANCHORS = {
    "what": "ask", "toolbox": "toolbox", "setup": "setup", "safety": "safety", "updating": "updating",
    "troubleshooting": "troubleshooting", "review-tiers": "tiers",
}  # fmt: skip


def version() -> str:
    m = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    assert m, "no version in pyproject.toml"
    return m.group(1)


# --- README and docs ----------------------------------------------------------------------------


def section(md: str, heading: str) -> str:
    """The body of the ## section whose heading contains heading, up to the next ## heading."""
    m = re.search(rf"^## [^\n]*{re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", md, re.M | re.S)
    assert m, f"no section {heading!r}"
    return m.group(1)


def renumber(page: str) -> str:
    """Number the landing page's sections 001, 002, ... in the order they appear."""
    n = iter(range(1, 100))
    return re.sub(r'<span class="run"><b>\d{3}</b>', lambda m: f'<span class="run"><b>{next(n):03d}</b>', page)


def playbook_chains() -> dict[str, list[str]]:
    """The tools each playbook's text names, in order, read from server.py's source (the Pages build can't import it)."""
    tree = ast.parse((ROOT / "unifi_mcp" / "server.py").read_text())
    names = {r["name"] for r in REGISTRY} | {n for n, _ in G.HELPERS + G.WRITE_HELPERS}
    names |= {n for hs in G.OPTIONAL_HELPERS.values() for n, _ in hs}
    texts = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            texts[node.name] = " ".join(c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str))
    out = {}
    for name, _ in G.PROMPTS + [p for ps in G.OPTIONAL_PROMPTS.values() for p in ps]:
        text = texts.get(name) or texts.get(name + "_prompt", "")
        chain = [t for t in dict.fromkeys(re.findall(r"[a-z][a-z0-9_]+", text)) if t in names and t != name]
        out[name] = chain or ([name] if name in names else [])
    return out


def summary(readme: str) -> tuple[str, str]:
    """The README's opening: the bold sentence, and the sentences after it (as Markdown)."""
    m = re.search(r'<p align="center"><b>(Ask your UniFi network anything\.)</b>\s*(.+?)</p>', readme, re.S)
    assert m, "README lost its opening sentence"
    return m.group(1), re.sub(r"\s+", " ", html_md(m.group(2))).strip()


def html_md(s: str) -> str:
    """The few HTML tags the README uses inline, as Markdown."""
    s = re.sub(r"<code>(.*?)</code>", r"`\1`", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    return re.sub(r"<b>(.*?)</b>", r"**\1**", s)


def bullets(md: str) -> list[tuple[str, str]]:
    """Top-level '- [emoji] **Title.** text' bullets as (title, text). A bold title may end in '.'
    or ':', or run on into its sentence ('**Every tool carries MCP hints** (...)')."""
    out = []
    for line in md.splitlines():
        m = re.match(r"- (?:[^\w\s*`\[<]+\s+)?\*\*(.+?)\*\*\s*(.+)$", line)
        if m:
            title, text = m.group(1), m.group(2)
            out.append((title.rstrip(".:"), text))
    assert out, "no bullets found"
    return out


def items(md: str) -> list[str]:
    """Every '- ' list item in md, as raw Markdown."""
    return re.findall(r"^- (.+)$", md, re.M)


def table(md: str) -> list[list[str]]:
    """The rows of the first Markdown table in md, header row first, separator dropped."""
    rows: list[list[str]] = []
    for line in md.splitlines():
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if not all(re.fullmatch(r":?-+:?", c) for c in cells):
            rows.append(cells)
    assert len(rows) > 1, "no table found"
    return rows


def asks(readme: str) -> list[str]:
    out = re.findall(r'^> \*"(.+?)"\*$', section(readme, "What it does"), re.M)
    assert out, "README lost its example asks"
    return out


def troubleshooting(readme: str) -> list[tuple[str, str]]:
    body = section(readme, "Troubleshooting")
    out = re.findall(r"<details>\s*<summary><b>(.+?)</b></summary>\s*(.*?)\s*</details>", body, re.S)
    assert out, "README lost its troubleshooting entries"
    return [(html_md(q), a.strip()) for q, a in out]


def tested(readme: str) -> str:
    m = re.search(r"^\*\*How the tools were tested\.\*\* (.+)$", section(readme, "Safety"), re.M)
    assert m, "README lost 'How the tools were tested'"
    return m.group(1)


def live_test() -> tuple[str, list[tuple[str, str]], str]:
    """The live write test, read from the text of docs/live-test.svg: (label, [(tools, result)], verdict)."""
    svg = (ROOT / "docs" / "live-test.svg").read_text()
    texts = [html.unescape(re.sub(r"<[^>]+>", "", t)) for t in re.findall(r"<text[^>]*>(.*?)</text>", svg, re.S)]
    verdict = next(i for i, t in enumerate(texts) if re.match(r"\d+ / \d+ passed", t))
    label = next(t for t in texts if t.startswith("live write test"))
    rows = texts[3:verdict]
    assert rows and len(rows) % 3 == 0 and all(r == "✓" for r in rows[2::3]), "docs/live-test.svg changed shape"
    return label, list(zip(rows[0::3], rows[1::3], strict=True)), texts[verdict]


def updating(readme: str) -> tuple[str, list[str], str]:
    body = section(readme, "When UniFi ships a new API version")
    paras = [p.strip() for p in body.strip().split("\n\n")]
    steps = re.findall(r"^\d\. (.+)$", body, re.M)
    ci = next(p for p in paras if p.startswith("CI runs"))
    assert len(steps) >= 3, "README lost the new-API-version steps"
    return paras[0], steps, ci


def releases(readme: str) -> list[tuple[str, str]]:
    para = section(readme, "Roadmap").strip().split("\n\n")[0]
    out = re.findall(r"\*\*(\d+\.\d+\.\d+)\*\* (.+?)(?= \*\*\d+\.\d+\.\d+\*\*|\Z)", para, re.S)
    assert len(out) >= 5, "README roadmap lost its release notes"
    return [(v, t.strip()) for v, t in out]


def tiers() -> tuple[str, list[list[str]]]:
    body = section((ROOT / "docs" / "network-playbook.md").read_text(), "Review tiers")
    intro = body.strip().split("\n\n")[0]
    rows = table(body)
    assert [r[0] for r in rows[1:]] == ["**Essentials**", "**Recommended**", "**Hardened**"], "tiers changed"
    return intro, rows


# --- Markdown: the parts the README uses ---------------------------------------------------------

ITALIC = r"(?<![*\w])\*(?![\s*])(.+?)(?<![\s*])\*(?![*\w])"


def _link(url: str, depth: int = 0, base: str = "") -> str:
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith("#"):
        home = ANCHORS.get(url[1:])
        return "../" * depth + "#" + home if home else REPO + url
    path, _, frag = url.partition("#")
    if frag in ANCHORS and path.endswith("network-playbook.md"):
        return "../" * depth + "#" + ANCHORS[frag]
    return BLOB + base + url


def inline(md: str, depth: int = 0, base: str = "") -> str:
    """Inline Markdown to HTML: code spans, bold, italics and links. Everything else is escaped."""
    codes: list[str] = []

    def stash(m: re.Match) -> str:
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    s = re.sub(r"`([^`]+)`", stash, md)
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(ITALIC, r"<em>\1</em>", s)
    s = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: f'<a href="{html.escape(_link(html.unescape(m.group(2)), depth, base))}">{m.group(1)}</a>',
        s,
    )
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)


def plain(md: str) -> str:
    """Markdown to plain text, for JSON-LD, llms.txt and meta tags."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md)
    s = s.replace("**", "").replace("`", "")
    s = re.sub(ITALIC, r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def blocks(md: str) -> str:
    """Block Markdown to HTML: paragraphs, '- ' lists and fenced code."""
    lines, out, i = md.strip("\n").split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("```"):
            lang, j = line[3:].strip(), i + 1
            while not lines[j].startswith("```"):
                j += 1
            code = html.escape("\n".join(lines[i + 1 : j]))
            cls = f' class="language-{lang}"' if lang else ""
            out.append(f"<pre><code{cls}>{code}</code></pre>")
            i = j + 1
        elif line.startswith("- "):
            j = i
            while j < len(lines) and lines[j].startswith("- "):
                j += 1
            out.append('<ul class="list">' + "".join(f"<li>{inline(x[2:])}</li>" for x in lines[i:j]) + "</ul>")
            i = j
        else:
            j = i
            while j < len(lines) and lines[j].strip() and not lines[j].startswith(("```", "- ")):
                j += 1
            out.append(f"<p>{inline(' '.join(lines[i:j]))}</p>")
            i = j
    return "\n".join(out)


def setup(readme: str) -> tuple[str, list[tuple[str, str, str, str]]]:
    """Setup as (intro html, [(title, body html, body markdown, plain text for HowTo)])."""
    body = section(readme, "Setup")
    parts = re.split(r"^\*\*(\d)\. (.+?)\*\*[ \t]*", body, flags=re.M)
    intro, steps = parts[0], []
    for k in range(1, len(parts), 3):
        title, md = parts[k + 1].rstrip("."), parts[k + 2].strip()
        text = [p for p in md.split("\n\n") if not p.startswith("```")]
        if text:
            txt = plain(" ".join(re.sub(r"^- ", "", ln) for ln in text[0].splitlines()))
        else:
            code = re.search(r"```\w*\n(.*?)```", md, re.S).group(1)
            txt = "Run: " + "; ".join(ln.split("  #")[0].strip() for ln in code.strip().splitlines())
        steps.append((title, blocks(md), md, txt))
    assert len(steps) == 5, "README setup lost its five numbered steps"
    return blocks(intro), steps


# --- Data from the registry ----------------------------------------------------------------------

TEXT, REGISTRY = G.render()
COUNTS = G.counts(REGISTRY)
SPEC = {e["api"]: e for e in G.SPECS}
APIS = ["helpers", "network", "cloud", "protect", "innerspace", "mobility"]
OPTIONAL = [a for a in APIS if SPEC.get(a, {}).get("optional")]
API_TITLE = {
    "helpers": "Helpers", "network": "UniFi Network API", "cloud": "Site Manager API",
    "protect": "UniFi Protect API", "innerspace": "UniFi InnerSpace API", "mobility": "UniFi Mobility API",
}  # fmt: skip
KIND_LABEL = {"read": "reads", "create": "creates, harmless", "disrupt": "can disrupt"}


def api_version(api: str) -> str:
    return G.spec_version(SPEC[api]) if api in SPEC else ""


def _docstrings() -> dict[str, str]:
    """The first sentence of each generated tool's description, read from unifi_mcp/tools.py
    without importing it (so the build needs no dependencies)."""
    out = {}
    for f in ast.parse((ROOT / "unifi_mcp" / "tools.py").read_text()).body:
        if isinstance(f, ast.FunctionDef) and (doc := ast.get_docstring(f)):
            lines = doc.splitlines()
            line = lines[1].strip() if len(lines) > 1 else ""
            if not line or re.match(r"[A-Z]+ /", line):
                continue
            line = re.split(r"\s+\*\*Note\*\*|\s+Filterable:", line)[0]
            first = re.split(r"(?<=[a-z0-9)])\. (?=[A-Z])", line)[0].rstrip(".") + "."
            out[f.name] = plain(first)
    return out


def tools() -> list[dict]:
    """Every tool the server can register, helpers first, in the order the README lists them."""
    docs = _docstrings()
    rows: list[dict] = []

    def add(name, api, group, k, what, method="", path="", link="", opt_in=None, write_helper=False):
        needs = []
        if k != "read":
            needs.append("UNIFI_READ_ONLY=false")
        if api in OPTIONAL:
            needs.append(f"UNIFI_APIS={api}")
        if opt_in:
            needs.append(f"{opt_in}=true")
        rows.append({
            "name": name, "api": api, "group": group, "kind": k, "method": method, "path": path,
            "summary": what, "docs": link, "opt_in": opt_in, "needs": needs, "default": not needs,
        })  # fmt: skip

    for n, d in G.HELPERS:
        add(n, "helpers", "Helpers", "read", d)
    for n, d in G.WRITE_HELPERS:
        add(n, "helpers", "Helpers, write mode only", "disrupt", d)
    for api in APIS[1:]:
        for n, d in G.OPTIONAL_HELPERS.get(api, []):
            add(n, api, API_TITLE[api].removeprefix("UniFi ").removesuffix(" API") + " helper", "read", d)
        for r in (r for r in REGISTRY if r["api"] == api):
            k = "read" if r["read_only"] else "disrupt" if r["destructive"] else "create"
            add(
                r["name"], api, r["tag"] or API_TITLE[api], k, docs.get(r["name"], r["summary"] + "."),
                r["method"], r["path"], r["docs"], r["opt_in"],
            )
    names = [r["name"] for r in rows]
    assert len(names) == len(set(names)), "duplicate tool names"
    return rows


def registered(rows: list[dict], read_only: bool = True, apis: frozenset = frozenset(), opt_ins: frozenset = frozenset()) -> list[dict]:
    """The tools unifi_mcp/server.py registers for a setting, by the same rule as main._registered. site.js
    applies this rule to the toolbox tiles; tests check it against generate_tools.counts."""
    return [
        r for r in rows
        if not (read_only and r["kind"] != "read")
        and not (r["api"] in OPTIONAL and r["api"] not in apis)
        and not (r["opt_in"] and r["opt_in"] not in opt_ins)
    ]  # fmt: skip


def kind(k: str) -> str:
    return f'<span class="k {k}">{KIND_LABEL[k]}</span>'


def call(row: dict) -> str:
    return f'<span class="call"><code>{row["name"]}</code>{kind(row["kind"])}</span>'


# --- Shared page parts --------------------------------------------------------------------------

CSS = (HERE / "style.css").read_text()
FONT = "fonts/schibsted-grotesk-latin-wght-normal.woff2"
ORG_ID = SITE + "#ry-ops"
ORG = {
    "@type": "Organization", "@id": ORG_ID, "name": BRAND, "url": BRAND_URL,
    "logo": {"@type": "ImageObject", "url": SITE + "ry-ops.png", "width": 512, "height": 512},
    "sameAs": ["https://github.com/ry-ops"],
}  # fmt: skip
# Applies a saved theme and the saved pause before first paint. It is the page's only inline
# script, and the Content-Security-Policy allows exactly it, by hash.
THEME_JS = (
    'try{var t=localStorage.getItem("theme");if(t)document.documentElement.dataset.theme=t;'
    'if(localStorage.getItem("motion")==="off")document.documentElement.classList.add("still")}catch(e){}'
    'document.documentElement.classList.add("js")'
)


def csp() -> str:
    digest = base64.b64encode(hashlib.sha256(THEME_JS.encode()).digest()).decode()
    return (
        f"default-src 'self'; script-src 'self' 'sha256-{digest}'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src https://api.github.com; object-src 'none'; "
        "base-uri 'self'; form-action 'none'"
    )


def ld_script(graph: list[dict]) -> str:
    blob = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    # "</" can't appear inside a script element; JSON allows "<\/" for it.
    return '<script type="application/ld+json">' + blob.replace("</", "<\\/") + "</script>"


def head(*, title: str, desc: str, url: str, depth: int, graph: list[dict], og_alt: str, robots: str = "") -> str:
    up = "../" * depth
    css = CSS.replace("url(fonts/", f"url({up}fonts/")
    robots = robots or "index, follow, max-image-preview:large, max-snippet:-1"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp()}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="{robots}">
<meta name="author" content="{BRAND}">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f2f0e9">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#181715">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{NAME} by {BRAND}">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}og.png">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{html.escape(og_alt)}">
<meta property="og:logo" content="{SITE}ry-ops.png">
<meta property="article:author" content="{BRAND_URL}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{html.escape(title)}">
<meta name="twitter:description" content="{html.escape(desc)}">
<meta name="twitter:image" content="{SITE}og.png">
<meta name="twitter:image:alt" content="{html.escape(og_alt)}">
<link rel="icon" href="{up}favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{up}ry-ops.png">
<link rel="author" href="{BRAND_URL}">
<link rel="alternate" type="text/plain" title="llms.txt" href="{up}llms.txt">
<link rel="alternate" type="application/json" title="Every tool, as JSON" href="{up}tools.json">
<link rel="alternate" type="application/json" title="A2A agent card" href="{up}agent-card.json">
<link rel="preload" href="{up}{FONT}" as="font" type="font/woff2" crossorigin>
<script>{THEME_JS}</script>
{ld_script(graph)}
<style>{css}</style>
<script src="{up}site.js" defer></script>
</head>"""


NAV = [
    ("#ask", "Ask it", True),
    ("#route", "How it works", True),
    ("#toolbox", "Toolbox", False),
    ("#safety", "Safety", False),
    ("tools/", "Tools", False),
    ("#setup", "Setup", False),
    ("#faq", "FAQ", True),
]


def header(depth: int) -> str:
    out = []
    for href, label, opt in NAV:
        cur = ""
        if depth:
            href, cur = ("./", ' aria-current="page"') if href == "tools/" else ("../" + href, "")
        out.append(f'<li{" class=opt" if opt else ""}><a href="{href}"{cur}>{label}</a></li>')
    home = "../" if depth else "./"
    return f"""<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
<div class="wrap">
<a class="by" href="{BRAND_URL}" title="ry-ops.dev">{art.ryops("mark", "ry-ops")}</a>
<span class="sep" aria-hidden="true">/</span>
<a class="brand" href="{home}">{NAME}</a>
<nav aria-label="Main"><ul>
{chr(10).join(out)}
</ul></nav>
<a class="star" href="{REPO}" title="Star {NAME} on GitHub">{STAR}<span class="w">Star</span><span class="n" data-stars="{SLUG}"></span></a>
<button class="toggle" type="button" aria-label="Dark theme" aria-pressed="false">{art.SUN}{art.MOON}</button>
</div>
</header>"""


def share(url: str, text: str) -> str:
    """Plain share-intent links: no third-party scripts, nothing loads until someone clicks."""
    u, t = quote(url, safe=""), quote(text, safe="")
    links = [
        ("X", f"https://x.com/intent/tweet?text={t}&url={u}"),
        ("LinkedIn", f"https://www.linkedin.com/sharing/share-offsite/?url={u}"),
        ("Bluesky", f"https://bsky.app/intent/compose?text={t}%20{u}"),
        ("Hacker News", f"https://news.ycombinator.com/submitlink?u={u}&t={t}"),
        ("Reddit", f"https://www.reddit.com/submit?url={u}&title={t}"),
    ]
    a = "".join(
        f'<a href="{html.escape(h)}" target="_blank" rel="noopener noreferrer">{n}<span class="sr"> (opens in a new tab)</span></a>'
        for n, h in links
    )
    return (
        f'<aside class="share" aria-label="Share this page"><span class="lbl">Share</span>{a}'
        f'<button class="copylink" type="button" data-url="{url}">Copy link</button>'
        f'<button class="native" type="button" data-url="{url}">Share…</button>'
        f'<a class="star" href="{REPO}">{STAR}Star on GitHub<span class="n" data-stars="{SLUG}"></span></a></aside>'
    )


def footer(ver: str, depth: int, url: str = SITE, text: str = TITLE) -> str:
    up = "../" * depth
    docs = [
        ("Command reference", BLOB + "docs/commands.md"),
        ("Network playbook", BLOB + "docs/network-playbook.md"),
        ("Troubleshooting", BLOB + "docs/troubleshooting.md"),
        ("Roadmap", BLOB + "docs/roadmap.md"),
        ("UniFi API docs", "https://developer.ui.com/"),
    ]
    project = [
        ("Releases", REPO + "/releases"),
        ("Issues", REPO + "/issues"),
        ("License", BLOB + "LICENSE"),
        ("Original project", UPSTREAM),
    ]
    machine = [
        ("Every tool", up + "tools/" if depth == 0 else "./"),
        ("llms.txt", up + "llms.txt"),
        ("llms-full.txt", up + "llms-full.txt"),
        ("tools.json", up + "tools.json"),
        ("agent-card.json", up + "agent-card.json"),
        ("sitemap.xml", up + "sitemap.xml"),
    ]

    def col(title: str, links: list[tuple[str, str]]) -> str:
        lis = "".join(f'<li><a href="{h}">{t}</a></li>' for t, h in links)
        return f"<div><h2>{title}</h2><ul>{lis}</ul></div>"

    return f"""<footer>
<div class="wrap">
{share(url, text)}
<div class="cols">
<div class="me">
<a class="by big" href="{BRAND_URL}">{art.ryops("mark")}<span>ry-ops</span></a>
<p>Hi, I'm Ryan, and ry-ops is the name I make things under. I build small tools for the computers and gadgets I use and share them openly, so anyone can see how they work. {NAME} lets an AI assistant like Claude look after a UniFi network, from the Wi-Fi to the devices on it. It started from <a href="{UPSTREAM}">Zachary King's original project</a>, and I've built on it since. Ubiquiti makes UniFi, but it doesn't make {NAME}. You'll find more of my work at <a href="{BRAND_URL}">ry-ops.dev</a>.</p>
<p>This page rebuilds itself from {NAME}'s own instructions and code every time I make a change, so it always matches the latest version. You're looking at version {ver}. It's free for anyone to use under the MIT license.</p>
</div>
{col("Docs", docs)}
{col("Project", project)}
{col("For machines", machine)}
</div>
<p class="legal"><a href="{BRAND_URL}">ry-ops.dev</a> · <a href="{REPO}">Source on GitHub</a> · UniFi is a trademark of Ubiquiti Inc. This project is independent and not affiliated with Ubiquiti.</p>
</div>
</footer>
</body>
</html>
"""


def site_nodes(desc: str) -> list[dict]:
    return [
        {"@type": "WebSite", "@id": SITE + "#website", "url": SITE, "name": NAME, "description": desc, "inLanguage": "en", "publisher": {"@id": ORG_ID}},
        ORG,
    ]  # fmt: skip


# --- Landing page --------------------------------------------------------------------------------

# One icon per README safety bullet; the build fails if a bullet has none.
SAFETY_ICONS = [
    ("Read-only by default", "readonly"),
    ("tools can change your network", "change"),
    ("Secrets stay out", "secrets"),
    ("What does reach the AI", "reach"),
    ("cut the server off", "cut"),
    ("Restarts and power-cycles", "power"),
    ("Forced deletes", "orphan"),
    ("Protect actions", "physical"),
    ("MCP hints", "hints"),
    ("Retries are careful", "retry"),
    ("Requests only go to", "host"),
    ("scanned for CVEs", "deps"),
    ("Releases are traceable", "release"),
    ("Never commit real keys", "keys"),
]


def safety_icon(title: str) -> str:
    hits = [i for key, i in SAFETY_ICONS if key in title]
    assert len(hits) == 1, f"no single icon for safety bullet {title!r}"
    return hits[0]


# Four of the README's example asks, with the tools that answer them.
CHAT = [
    ("Is anything on my network offline?", ["get_site_status"]),
    ("Make 10 guest Wi-Fi vouchers that last a day.", ["generate_vouchers"]),
    (
        "Block the Hotspot zone from reaching the Internal zone, then show me where the rule landed.",
        ["list_firewall_zones", "create_firewall_policy", "get_user_defined_firewall_policy_ordering"],
    ),
    ("Audit my network's security. Does it meet Recommended?", ["audit_network"]),
]

# The README FAQ doesn't exist; these questions are mine, and each answer is a README sentence the
# build reads, so the answers can't drift. (question, lead-in, where the answer comes from)
FAQ = [
    ("Does it need a VPN or my console's IP address?", "No.", ("what", "Works from anywhere")),
    ("Can it change my network?", "Only if you let it.", ("what", "Read-only until you say otherwise")),
    ("Does the AI ever see my Wi-Fi passwords?", "Not unless you turn that on.", ("safety", "Secrets stay out of the AI's context")),
    ("What does the AI see?", "", ("safety", "What does reach the AI")),
    ("What happens if it restarts the gateway or a switch?", "", ("safety", "Restarts and power-cycles show what they'd take down")),
    ("Which changes should I make on site instead?", "", ("safety", "Some changes can cut the server off mid-change")),
    ("Can it check my network's security?", "Yes.", ("what", "Reviews your security")),
    ("Does it work with UniFi Protect?", "Yes, if you turn it on.", ("what", "UniFi Protect too, if you want it")),
    ("Has it been tested on real hardware?", "Yes.", ("what", "Tested on a real console")),
    ("Does it cover the whole UniFi Network API?", "Yes.", ("what", "Covers the whole Network API")),
    ("Where do the tools come from?", "UniFi's own API specs.", ("what", "Generated from UniFi's official specs")),
    ("How do I install it?", "In Claude Code, as a plugin; anywhere else, with uvx.", ("install", None)),
    ("Can I give the AI fewer tools?", "Yes.", ("what", "Lean, mean or aNgRy")),
    ("Can I try it without a UniFi account?", "Yes.", ("what", "Try it without UniFi")),
    ("Can it work without UniFi's cloud?", "Yes, in local mode.", ("what", "Or straight to the console")),
    ("Does it run in Docker or Kubernetes?", "Yes.", ("what", "Runs where you want it")),
    ("Will it ask me before a risky change?", "Yes.", ("what", "Guards the risky calls")),
    ("Can it tell me if my internet went down?", "Yes, with a playbook.", ("what", "Playbooks that chain the tools")),
    ("Can it troubleshoot one slow device?", "Yes, with a playbook.", ("what", "Playbooks that chain the tools")),
    ("Can it find a bad cable or the busiest access point?", "Yes.", ("what", "Spots physical problems")),
    ("How do I check what my UniFi API key can reach?", "Ask for unifi_health.", ("what", "Works from anywhere")),
    ("Where do I get the API key?", "", ("setup", 1)),
    ("What happens when UniFi ships a new API version?", "", ("ci", None)),
]  # fmt: skip


def faq(readme: str) -> list[tuple[str, str]]:
    what = dict(bullets(section(readme, "What it does")))
    safe = dict(bullets(section(readme, "Safety")))
    _, setup_steps = setup(readme)
    _, _, ci = updating(readme)
    out = []
    for q, lead, (src, key) in FAQ:
        if src == "what":
            a = what[key]
        elif src == "safety":
            a = safe[key]
        elif src == "setup":
            a = items(setup_steps[0][2])[key]
        elif src == "install":
            a = " ".join(items(setup_steps[1][2])[:2])
        else:
            a = ci
        out.append((q, f"{lead} {a}".strip()))
    return out


def toolbox(rows: list[dict]) -> str:
    """The settings preview: chips for UNIFI_READ_ONLY, UNIFI_APIS and the microphone opt-in, the
    tiles they light, and the env lines to paste. Without JavaScript it shows the defaults."""
    groups = []
    for api in APIS:
        mine = [r for r in rows if r["api"] == api]
        label = API_TITLE[api] + (f" v{api_version(api)}" if api_version(api) else "")
        if api in OPTIONAL:
            label += " · opt-in"
        groups.append((api, label, mine))
    default = registered(rows)
    kc = {k: sum(r["kind"] == k for r in default) for k in KIND_LABEL}
    opt_in = sorted({r["opt_in"] for r in rows if r["opt_in"]})
    assert len(opt_in) == 1, "the toolbox shows one opt-in switch"
    ro = (
        '<button class="chip" type="button" data-ro="true" aria-pressed="true">true</button>'
        '<button class="chip" type="button" data-ro="false" aria-pressed="false">false</button>'
    )
    apis = "".join(f'<button class="chip" type="button" data-opt="{a}" aria-pressed="false">{a}</button>' for a in OPTIONAL)
    mic = f'<button class="chip" type="button" data-optin="{opt_in[0]}" aria-pressed="false">true</button>'
    legend = "".join(
        f'<li><i class="sw {k}" aria-hidden="true"></i><b data-kc="{k}">{kc[k]}</b> {KIND_LABEL[k]}</li>' for k in KIND_LABEL
    )
    return f"""<div class="config">
<div class="knobs" role="group" aria-label="Preview your settings">
<div><span class="lbl">UNIFI_READ_ONLY</span>{ro}</div>
<div><span class="lbl">UNIFI_APIS</span>{apis}</div>
<div><span class="lbl">{opt_in[0]}</span>{mic}</div>
</div>
<p class="sum" aria-live="polite"><b data-total="{len(rows)}">{len(default)}</b> of {len(rows)} tools registered</p>
<ul class="legend">{legend}</ul>
<pre class="env"><code>UNIFI_READ_ONLY=true
UNIFI_APIS=</code></pre>
</div>
<figure class="tilebox">{art.tiles(groups)}</figure>"""


def landing(readme: str, ver: str, rows: list[dict]) -> str:
    c, by = COUNTS, {r["name"]: r for r in rows}
    allc = len(rows)
    bold, rest = summary(readme)
    desc = (
        f"UniFi MCP server via api.ui.com or your LAN: all {c['network']} Network API calls, generated from "
        "UniFi's official specs. Read-only by default, with a demo network."
    )
    what = bullets(section(readme, "What it does"))
    safety = [(t, d) for t, d in bullets(section(readme, "Safety")) if not t.startswith("`")]
    for t, _ in safety:
        safety_icon(t)
    questions = asks(readme)
    for q, names in CHAT:
        assert q in questions, f"README no longer asks {q!r}"
        for n in names:
            assert n in by, f"no tool {n}"
    setup_intro, steps = setup(readme)
    faqs = faq(readme)
    trouble = troubleshooting(readme)
    tier_intro, tier_rows = tiers()
    up_intro, up_steps, up_ci = updating(readme)
    rel = releases(readme)
    assert rel[-1][0] == ver, f"README roadmap ends at {rel[-1][0]}, not {ver}"
    test_label, test_rows, test_verdict = live_test()

    app_id, page_id = SITE + "#app", SITE + "#webpage"
    graph = [
        *site_nodes(desc),
        {
            "@type": "WebPage", "@id": page_id, "url": SITE, "name": TITLE, "description": desc, "inLanguage": "en",
            "isPartOf": {"@id": SITE + "#website"}, "about": {"@id": app_id}, "mainEntity": {"@id": app_id},
            "author": {"@id": ORG_ID}, "publisher": {"@id": ORG_ID},
            "primaryImageOfPage": {"@type": "ImageObject", "url": SITE + "og.png", "width": 1200, "height": 630},
            "dateModified": date.today().isoformat(),
            "speakable": {"@type": "SpeakableSpecification", "cssSelector": ["#top-h", ".hero .lede", ".faq p"]},
            "breadcrumb": {"@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": NAME, "item": SITE}]},
        },
        {
            "@type": "SoftwareApplication", "@id": app_id, "name": NAME, "alternateName": "UniFi MCP Server",
            "description": plain(f"{bold} {rest}"), "url": SITE,
            "applicationCategory": "DeveloperApplication", "applicationSubCategory": "Model Context Protocol server",
            "operatingSystem": "Linux, macOS, Windows", "softwareVersion": ver,
            "softwareRequirements": "uv (or Python 3.12+, or a container runtime); a UniFi console, linked to a UniFi account with remote management on or reachable on the LAN",
            "license": "https://opensource.org/licenses/MIT", "isAccessibleForFree": True,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "downloadUrl": "https://pypi.org/project/unifi-cloud-mcp/", "installUrl": SITE + "#setup",
            "releaseNotes": REPO + "/releases", "isBasedOn": UPSTREAM,
            "softwareHelp": {"@type": "CreativeWork", "url": BLOB + "docs/troubleshooting.md"},
            "image": SITE + "og.png", "screenshot": SITE + "og.png",
            "sameAs": [REPO, "https://pypi.org/project/unifi-cloud-mcp/"],
            "author": {"@id": ORG_ID}, "publisher": {"@id": ORG_ID},
            "featureList": [f"{t}: {plain(d)}" for t, d in what],
            "keywords": "UniFi, Ubiquiti, UniFi Network API, UniFi Protect, MCP, Model Context Protocol, Claude, "
            "AI assistant, AI agent, homelab, network management, network automation, api.ui.com, Site Manager, "
            "UniFi InnerSpace, UniFi Mobility, switch port report, Wi-Fi clients, firewall policies, "
            "Claude Code plugin, PyPI, uvx, Docker, Kubernetes, local mode, demo mode, MCP elicitation, OpenAPI, "
            "generated from official API specs, read-only by default",
        },
        {
            "@type": "SoftwareSourceCode", "@id": SITE + "#source", "name": NAME, "codeRepository": REPO,
            "programmingLanguage": {"@type": "ComputerLanguage", "name": "Python"}, "runtimePlatform": "Python 3.12+",
            "license": "https://opensource.org/licenses/MIT", "targetProduct": {"@id": app_id},
            "author": {"@id": ORG_ID}, "version": ver, "isBasedOn": UPSTREAM,
        },
        {
            "@type": "FAQPage", "@id": SITE + "#faq", "isPartOf": {"@id": page_id},
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}}
                for q, a in faqs
            ],
        },
        {
            "@type": "HowTo", "@id": SITE + "#setup", "name": "How to connect Claude to your UniFi network with unifi-mcp-server",
            "description": plain(setup_intro_md(readme)),
            "tool": [{"@type": "HowToTool", "name": "Python 3.12+ with uv"}, {"@type": "HowToTool", "name": "A UniFi console with remote management on"}],
            "step": [
                {"@type": "HowToStep", "position": i, "name": t, "text": p, "url": f"{SITE}#step-{i}"}
                for i, (t, _, _, p) in enumerate(steps, 1)
            ],
        },
    ]  # fmt: skip

    facts = [
        (c["total"], "tools by default"),
        (c["network"], "Network API calls, all of them"),
        (c["read"], "registered out of the box"),
        (c["cloud"], "Site Manager tools"),
        (allc, "with Protect, InnerSpace and Mobility"),
    ]
    fact_lis = "".join(f'<li><b data-count="{n}">{n}</b><span>{w}</span></li>' for n, w in facts)
    fact_lis += f"<li><b>v{ver}</b><span>latest release, MIT</span></li>"

    chat = "".join(
        f'<li><p class="q">{html.escape(q)}</p><div class="calls">{"".join(call(by[n]) for n in names)}</div>'
        f'<p class="a">{html.escape(by[names[0]]["summary"])}</p></li>'
        for q, names in CHAT
    )
    ticker = "".join(f"<li>{html.escape(a)}</li>" for a in questions)
    ticker += "".join(f'<li aria-hidden="true">{html.escape(a)}</li>' for a in questions)
    stops = [
        ("MCP client", "Claude Desktop, Claude Code, any MCP client"),
        (NAME, "started by your client, MCP over stdio"),
        ("api.ui.com", "your API key; or the console itself in local mode"),
        ("cloud connector", "UniFi's, running on your console"),
        ("Network API", f"v{c['network_version']}, all {c['network']} calls"),
    ]
    whats = "".join(f"<li><h3>{html.escape(t)}</h3><p>{inline(d)}</p></li>" for t, d in what)
    cards = "".join(
        f'<li><span class="n">{i:02d}</span>{art.icon(safety_icon(t))}<h3>{inline(t)}</h3><p>{inline(d)}</p></li>'
        for i, (t, d) in enumerate(safety, 1)
    )
    tier_trs = "".join(
        f'<tr><th scope="row">{art.tier_mark(i)}{inline(a)}</th><td>{inline(b)}</td></tr>'
        for i, (a, b) in enumerate(tier_rows[1:], 1)
    )
    term = "".join(
        f'<li style="--i:{i}"><span class="cmd">{html.escape(t)}</span><span class="res">{html.escape(r)}</span><span class="ok" aria-hidden="true">✓</span></li>'
        for i, (t, r) in enumerate(test_rows)
    )
    term += f'<li class="v" style="--i:{len(test_rows)}">{html.escape(test_verdict)}</li>'
    up_lis = "".join(f"<li>{inline(s)}</li>" for s in up_steps)
    rel_lis = "".join(
        f'<li id="v{v.replace(".", "-")}"><b>{v}</b><p>{inline(t)}</p></li>' for v, t in rel
    )
    api_rows = []
    for api in APIS:
        mine = [r for r in rows if r["api"] == api]
        reads = sum(r["kind"] == "read" for r in mine)
        how = f"<code>UNIFI_APIS={api}</code>" if api in OPTIONAL else "always"
        ver_s = f"v{api_version(api)}" if api_version(api) else "this server"
        api_rows.append(
            f'<tr><th scope="row"><a href="tools/#{api}">{API_TITLE[api]}</a></th><td>{ver_s}</td>'
            f'<td class="num">{len(mine)}</td><td class="num">{reads}</td><td>{how}</td></tr>'
        )
    prompt_trs = "".join(f'<tr><th scope="row"><code>{n}</code></th><td>{html.escape(d)}</td></tr>' for n, d in G.PROMPTS)
    prompt_trs += "".join(
        f'<tr><th scope="row"><code>{n}</code></th><td>{html.escape(d)} <span class="k opt">{api}</span></td></tr>'
        for api, ps in G.OPTIONAL_PROMPTS.items() for n, d in ps
    )
    res_trs = "".join(f'<tr><th scope="row"><code>{html.escape(u)}</code></th><td>{html.escape(d)}</td></tr>' for u, d in G.RESOURCES)
    step_lis = "".join(
        f'<li id="step-{i}"><div><h3>{html.escape(t)}</h3>{b}</div></li>' for i, (t, b, _, _) in enumerate(steps, 1)
    )
    faq_items = "".join(f"<div><h3>{html.escape(q)}</h3><p>{inline(a)}</p></div>" for q, a in faqs)
    trouble_items = "".join(
        f'<details class="opt"><summary>{inline(q)}</summary><div>{blocks(a)}</div></details>' for q, a in trouble
    )
    og_alt = (
        f"unifi-mcp-server by ry-ops: ask your UniFi network anything. {c['total']} tools by default, "
        f"{c['read']} that only read out of the box, {allc} with Protect, InnerSpace and Mobility."
    )

    cov_label = {"yes": "Yes", "partly": "Partly", "no": "Not yet", "na": "n/a"}
    cov_trs = "".join(
        f'<tr><th scope="row" data-label="Area">{inline(r["area"])}</th>'
        f'<td class="num" data-label="Tools">{r["tools"] if r["tools"] is not None else "–"}</td>'
        f'<td data-label="Live"><span class="live {r["live"]}">{cov_label[r["live"]]}</span> {inline(r["where"])}</td>'
        f'<td data-label="Automated tests">{inline(r["auto"])}</td></tr>'
        for r in G.coverage(REGISTRY))
    chains = playbook_chains()
    writes = {r["name"] for r in REGISTRY if not r["read_only"]} | {n for n, _ in G.WRITE_HELPERS}
    protect = {n for n, _ in G.OPTIONAL_PROMPTS.get("protect", [])}

    def play_li(name: str, what: str) -> str:
        chain = chains.get(name, [])
        tags = []
        if name in protect:
            tags.append('<span class="tag">Protect</span>')
        if any(t in writes for t in chain):
            tags.append('<span class="tag w">asks before changes</span>')
        steps = "".join(f'<li style="--i:{k}"><code>{html.escape(t)}</code></li>' for k, t in enumerate(chain))
        return (f'<li class="play"><h3><code>{html.escape(name)}</code></h3>{"".join(tags)}<p>{inline(what)}</p>'
                f'<ol class="chain" aria-label="Tools it chains">{steps}</ol></li>')

    plays = "".join(play_li(n, d) for n, d in G.PROMPTS + [x for ps in G.OPTIONAL_PROMPTS.values() for x in ps])
    n_plays = len(G.PROMPTS) + sum(len(v) for v in G.OPTIONAL_PROMPTS.values())
    anywhere = [
        ("Try it, no account", "UNIFI_DEMO=true uvx unifi-cloud-mcp", "A made-up home network with planted problems. No key, nothing sent anywhere."),
        ("Any MCP client", "uvx unifi-cloud-mcp", "Straight from PyPI; your client starts it. Claude Desktop, Cursor and others."),
        ("Claude Code plugin", "/plugin install unifi-cloud@ry-ops", "Asks for the key, keeps it in the credential store, and installs the playbooks as skills."),
        ("Container", "docker run -i --rm -e UNIFI_API_KEY ghcr.io/ry-ops/unifi-mcp-server", "amd64 and arm64, signed build provenance."),
        ("On your LAN", "UNIFI_LOCAL_URL=https://192.168.1.1 uvx unifi-cloud-mcp", "Talks to the console directly with its certificate pinned. No cloud in the path."),
        ("Shared over HTTP", "UNIFI_MCP_TRANSPORT=http UNIFI_MCP_AUTH_TOKEN=… uvx unifi-cloud-mcp", "One server for clients on other machines, behind a bearer token. Kubernetes manifests included."),
    ]
    run_lis = "".join(f'<li><h3>{html.escape(t)}</h3><pre><code>{html.escape(cmd)}</code></pre><p>{html.escape(d)}</p></li>' for t, cmd, d in anywhere)
    run_lis += f'<li class="glama"><h3>Or in your browser</h3><p>The <a href="https://glama.ai/mcp/servers/ry-ops/unifi-mcp-server">Glama listing</a> runs the demo network: call any tool online, no install.</p></li>'

    side_tools = [n for n, _ in G.HELPERS if len(n) <= 24] + [r["name"] for r in REGISTRY if not r["optional"] and r["read_only"] and len(r["name"]) <= 24][:22]
    hero_side_art = art.hero_side(side_tools, c["total"], len(G.PROMPTS) + sum(len(v) for v in G.OPTIONAL_PROMPTS.values()),
                                  [(e["title"].removesuffix(" API").removeprefix("UniFi "), G.spec_version(e)) for e in G.SPECS])
    return renumber(f"""{head(title=TITLE, desc=desc, url=SITE, depth=0, graph=graph, og_alt=og_alt)}
{header(0)}
<main id="main">

<section class="hero" aria-labelledby="top-h">
<div class="wrap">
<div class="herogrid">
<div class="herotext">
<span class="run"><a href="{BRAND_URL}">ry-ops</a> / {NAME} / v{ver}</span>
<h1 id="top-h">Ask your UniFi network <em>anything.</em></h1>
<p class="lede">{inline(rest)}</p>
<ul class="cta">
<li><a class="btn on" href="#setup">Set it up</a></li>
<li><a class="btn" href="{REPO}">{STAR}Star on GitHub<span class="n" data-stars="{SLUG}"></span></a></li>
<li><a class="btn" href="tools/">Browse all {allc} tools</a></li>
</ul>
</div>
<figure class="heroside">{hero_side_art}</figure>
</div>
<figure class="heroart">
{art.hero_wide()}
{art.hero_narrow()}
<button class="motion" type="button" aria-pressed="false">Pause motion</button>
</figure>
<ul class="facts">{fact_lis}</ul>
</div>
</section>

<section class="band" id="ask" aria-labelledby="ask-h">
<div class="wrap">
<span class="run"><b>001</b> / Ask it</span>
<div class="split">
<div>
<h2 id="ask-h">What can you ask it?</h2>
<p class="intro">Anything the UniFi Network API can answer or do, in plain English. The assistant picks the tools; each one is marked as one that reads, creates something harmless, or can disrupt your network, so your client can stop and ask you first.</p>
<p class="intro">Out of the box only the {c['read']} tools that read are registered. The ones that change things wait for <code>UNIFI_READ_ONLY=false</code>.</p>
</div>
<ol class="chat" data-reveal aria-label="Four requests and the tools that answer them">{chat}</ol>
</div>
</div>
<div class="ticker"><ul aria-label="More things to ask">{ticker}</ul></div>
</section>

<section class="band alt" id="route" aria-labelledby="route-h">
<div class="wrap">
<span class="run"><b>002</b> / How it reaches your console</span>
<h2 id="route-h">How does it reach your console without a VPN?</h2>
<p class="intro">{inline(dict(what)["Works from anywhere"])}</p>
<figure class="routeart">{art.route(stops, c["network_version"])}</figure>
<h3 class="sub" id="what">What does it do?</h3>
<ul class="cards three" data-reveal>{whats}</ul>
</div>
</section>

<section class="band" id="playbooks" aria-labelledby="playbooks-h">
<div class="wrap">
<span class="run"><b>000</b> / Playbooks</span>
<h2 id="playbooks-h">{n_plays} playbooks that chain the tools for you</h2>
<p class="intro">Ask in a sentence and a playbook runs the checks a network engineer would, in order, and reads the answers together. Each card shows the tools it reaches for. They come as MCP prompts in any client and as skills in the Claude Code plugin; the ones that change things stop and ask first.</p>
<ul class="plays" data-reveal>{plays}</ul>
</div>
</section>

<section class="band" id="toolbox" aria-labelledby="toolbox-h">
<div class="wrap">
<span class="run"><b>003</b> / The toolbox</span>
<h2 id="toolbox-h">Which tools does it load?</h2>
<p class="intro">One tool for each call in UniFi's API specs, plus {c['helpers']} helpers. Two settings decide which ones your assistant sees: <code>UNIFI_READ_ONLY</code> and <code>UNIFI_APIS</code>. Pick values below to see exactly what registers. Each square is one tool.</p>
{toolbox(rows)}
<table class="tbl stack apis">
<caption>Every API it covers</caption>
<thead><tr><th scope="col">API</th><th scope="col">Spec</th><th scope="col" class="num">Tools</th><th scope="col" class="num">Only read</th><th scope="col">Loaded</th></tr></thead>
<tbody>{"".join(api_rows)}</tbody>
</table>
<div class="split even">
<table class="tbl stack"><caption>Prompt playbooks</caption><thead><tr><th scope="col">Playbook</th><th scope="col">What it does</th></tr></thead><tbody>{prompt_trs}</tbody></table>
<table class="tbl stack"><caption>Resources, read-only</caption><thead><tr><th scope="col">URI</th><th scope="col">Contents</th></tr></thead><tbody>{res_trs}</tbody></table>
</div>
<p style="margin-top:22px"><a href="tools/">Search every tool</a> · <a href="{BLOB}docs/commands.md">docs/commands.md</a> · <a href="agent-card.json">A2A agent card</a></p>
</div>
</section>

<section class="band alt" id="safety" aria-labelledby="safety-h">
<div class="wrap">
<span class="run"><b>004</b> / Safety</span>
<h2 id="safety-h">How does it keep your network safe?</h2>
<p class="intro">A model can misread a request, and the key reaches your whole network. So the limits live in the server, not in the prompt: {len(safety)} of them, straight from the README.</p>
<ul class="cards" data-reveal>{cards}</ul>
</div>
</section>

<section class="band" id="tiers" aria-labelledby="tiers-h">
<div class="wrap">
<span class="run"><b>005</b> / Review tiers</span>
<h2 id="tiers-h">Does your network meet Recommended?</h2>
<p class="intro">{inline(tier_intro)} <code>plan_network_setup</code> turns a tier into a create-only plan, and in write mode <code>apply_network_setup</code> runs it and <code>undo_network_setup</code> takes it back.</p>
<table class="tbl stack tiers">
<thead><tr><th scope="col">Tier</th><th scope="col">Requires</th></tr></thead>
<tbody>{tier_trs}</tbody>
</table>
<p style="margin-top:18px"><a href="{BLOB}docs/network-playbook.md">The network playbook</a>: accepting a finding on purpose, planning and applying a setup.</p>
</div>
</section>

<section class="band alt" id="tested" aria-labelledby="tested-h">
<div class="wrap">
<span class="run"><b>006</b> / Tested on a real console</span>
<div class="split">
<div>
<h2 id="tested-h">Has every tool been run against real hardware?</h2>
<p class="intro">{inline(tested(readme))}</p>
</div>
<figure class="term" data-reveal role="img" aria-label="{html.escape(test_label)}: {html.escape(test_verdict)}">
<div class="bar" aria-hidden="true"><i></i><i></i><i></i><span>{html.escape(test_label)}</span></div>
<ol aria-hidden="true">{term}</ol>
</figure>
</div>
<h3 class="sub" id="coverage">What has been tested, area by area?</h3>
<p class="intro">{G.test_count()} automated tests run on every pull request, with no console and no key. The live column says what has also been run against real hardware, and what hasn't yet.</p>
<table class="tbl stack cov">
<caption>Test coverage</caption>
<thead><tr><th scope="col">Area</th><th scope="col" class="num">Tools</th><th scope="col">Live on real hardware</th><th scope="col">What the automated tests check</th></tr></thead>
<tbody>{cov_trs}</tbody>
</table>
</div>
</section>

<section class="band" id="updating" aria-labelledby="updating-h">
<div class="wrap">
<span class="run"><b>007</b> / Keeping up with UniFi</span>
<h2 id="updating-h">What happens when UniFi ships a new API version?</h2>
<div class="current"><p><b>Current today.</b> {inline(dict(what)["On UniFi's current APIs"])}</p>
<ul class="vers">{"".join(f'<li><span>{html.escape(e["title"].removesuffix(" API").removeprefix("UniFi "))}</span><b>v{G.spec_version(e)}</b></li>' for e in G.SPECS)}</ul></div>
<p class="intro">{inline(up_intro)}</p>
<ol class="mini">{up_lis}</ol>
<p class="intro">{inline(up_ci)}</p>
<h3 class="sub" id="releases">What changed in each release?</h3>
<ol class="timeline" aria-label="Releases, oldest first">{rel_lis}</ol>
</div>
</section>

<section class="band" id="anywhere" aria-labelledby="anywhere-h">
<div class="wrap">
<span class="run"><b>000</b> / Run it anywhere</span>
<h2 id="anywhere-h">Running in thirty seconds, wherever you work</h2>
<p class="intro">One package, the same tools and the same safety rules in every way you run it.</p>
<ul class="anywhere" data-reveal>{run_lis}</ul>
</div>
</section>

<section class="band alt" id="setup" aria-labelledby="setup-h">
<div class="wrap">
<span class="run"><b>008</b> / Setup</span>
<h2 id="setup-h">How do you set it up?</h2>
<div class="intro">{setup_intro}</div>
<ol class="steps">{step_lis}</ol>
</div>
</section>

<section class="band" id="faq" aria-labelledby="faq-h">
<div class="wrap">
<span class="run"><b>009</b> / FAQ</span>
<h2 id="faq-h">Questions people ask</h2>
<div class="faq">{faq_items}</div>
<h3 class="sub" id="troubleshooting">Something isn't working?</h3>
<div class="trouble">{trouble_items}</div>
<p style="margin-top:18px">There's more in <a href="{BLOB}docs/troubleshooting.md">docs/troubleshooting.md</a>.</p>
</div>
</section>

</main>
{footer(ver, 0)}""")


def setup_intro_md(readme: str) -> str:
    return section(readme, "Setup").strip().split("\n\n")[0]


# --- Tools page ----------------------------------------------------------------------------------


def tools_page(ver: str, rows: list[dict]) -> str:
    url = SITE + "tools/"
    c = COUNTS
    title = f"All {len(rows)} unifi-mcp-server tools, by UniFi API"
    desc = (
        f"Every unifi-mcp-server tool: {c['total']} by default and {len(rows) - c['total']} more for Protect, "
        "InnerSpace and Mobility, each with its HTTP call, its risk and what turns it on."
    )
    graph = [
        *site_nodes(desc),
        {
            "@type": "CollectionPage", "@id": url + "#webpage", "url": url, "name": title, "description": desc,
            "inLanguage": "en", "isPartOf": {"@id": SITE + "#website"}, "about": {"@id": SITE + "#app"},
            "author": {"@id": ORG_ID}, "publisher": {"@id": ORG_ID},
            "breadcrumb": {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": NAME, "item": SITE},
                {"@type": "ListItem", "position": 2, "name": "Tools", "item": url},
            ]},
            "mainEntity": {
                "@type": "ItemList", "numberOfItems": len(rows),
                "itemListElement": [
                    {"@type": "ListItem", "position": i, "name": r["name"], "url": f"{url}#{r['name']}", "description": r["summary"]}
                    for i, r in enumerate(rows, 1)
                ],
            },
        },
    ]  # fmt: skip
    idx = "".join(
        f'<li><a href="#{api}">{API_TITLE[api]} <span>{sum(r["api"] == api for r in rows)}</span></a></li>' for api in APIS
    )
    sections = []
    for api in APIS:
        mine = [r for r in rows if r["api"] == api]
        trs = []
        for group in dict.fromkeys(r["group"] for r in mine):
            trs.append(f'<tr class="grp"><th colspan="4" scope="colgroup">{html.escape(group)}</th></tr>')
            for r in (r for r in mine if r["group"] == group):
                text = " ".join([r["name"], r["summary"], r["group"], api, r["path"]]).lower()
                callc = (
                    f'<code>{r["method"]} {html.escape(r["path"])}</code> <a class="ext" href="{r["docs"]}">UniFi docs<span class="sr"> for {r["name"]}</span></a>'
                    if r["method"]
                    else '<span class="muted">helper in this server</span>'
                )
                needs = "<br>".join(f"<code>{html.escape(n)}</code>" for n in r["needs"]) or '<span class="muted">nothing, on by default</span>'
                trs.append(
                    f'<tr id="{r["name"]}" data-k="{r["kind"]}" data-api="{api}" data-text="{html.escape(text)}">'
                    f'<th scope="row"><a href="#{r["name"]}"><code>{r["name"]}</code></a>{kind(r["kind"])}<p>{html.escape(r["summary"])}</p></th>'
                    f'<td class="callc">{callc}</td><td class="needs">{needs}</td></tr>'
                )
        ver_s = f" v{api_version(api)}" if api_version(api) else ""
        opt = f" · needs <code>UNIFI_APIS={api}</code>" if api in OPTIONAL else ""
        sections.append(
            f'<section class="area" id="{api}" aria-labelledby="h-{api}"><h2 id="h-{api}">{API_TITLE[api]}'
            f"<small>{len(mine)} tools{ver_s}{opt}</small></h2>"
            '<table class="tbl stack tools"><thead><tr><th scope="col">Tool</th><th scope="col">HTTP call</th>'
            '<th scope="col">Registered when</th></tr></thead>'
            f"<tbody>{''.join(trs)}</tbody></table></section>"
        )
    kinds = {k: sum(r["kind"] == k for r in rows) for k in KIND_LABEL}
    og_alt = f"unifi-mcp-server by ry-ops: all {len(rows)} tools for the UniFi Network, Site Manager, Protect, InnerSpace and Mobility APIs."
    api_chips = '<button class="chip" type="button" data-fapi="" aria-pressed="true">Every API</button>' + "".join(
        f'<button class="chip" type="button" data-fapi="{a}" aria-pressed="false">{a}</button>' for a in APIS
    )
    return f"""{head(title=title, desc=desc, url=url, depth=1, graph=graph, og_alt=og_alt)}
{header(1)}
<main id="main">
<section class="hero slim" aria-labelledby="top-h">
<div class="wrap">
<span class="run"><b>003</b> / <a href="../">{NAME}</a> / tools</span>
<h1 id="top-h">Every tool, <em>all {len(rows)} of them.</em></h1>
<p class="lede">{c['total']} load by default and {len(rows) - c['total']} more with <code>UNIFI_APIS</code>. {kinds['read']} only read, {kinds['create']} create something harmless, and {kinds['disrupt']} can disrupt your network. I generate this list from the same OpenAPI specs the server's tools come from, so each call below is the one it sends.</p>
<ul class="areaidx">{idx}</ul>
</div>
</section>
<div class="wrap">
<div class="filters" role="search">
<label class="sr" for="q">Search tools</label>
<input id="q" type="search" placeholder="Search: firewall, voucher, camera, /v1/sites…" autocomplete="off" spellcheck="false">
<div class="kinds" role="group" aria-label="What it can do">
<button class="chip" type="button" data-kind="" aria-pressed="true">All</button>
<button class="chip" type="button" data-kind="read" aria-pressed="false">Reads</button>
<button class="chip" type="button" data-kind="create" aria-pressed="false">Creates</button>
<button class="chip" type="button" data-kind="disrupt" aria-pressed="false">Can disrupt</button>
</div>
<div class="kinds" role="group" aria-label="API">{api_chips}</div>
<p class="count" aria-live="polite">{len(rows)} tools</p>
</div>
{"".join(sections)}
<p class="none">No tool matches. Try fewer words.</p>
</div>
</main>
{footer(ver, 1, url, title)}"""


# --- Text files for answer engines ---------------------------------------------------------------

DOCS = [
    ("README", "README.md", "overview, setup, safety, how the tools were tested, troubleshooting"),
    ("Command reference", "docs/commands.md", "every tool with its HTTP call and whether it changes anything"),
    ("Network playbook", "docs/network-playbook.md", "asks mapped to tools, review tiers, setup plans, filters"),
    ("Troubleshooting", "docs/troubleshooting.md", "errors, console rules the spec doesn't mention, what the API can't reach"),
    ("Roadmap", "docs/roadmap.md", "what's done and what's next"),
    ("A2A agent card", "docs/agent-card.json", "skills, tools and auth for other agents"),
]


def llms_txt(readme: str) -> str:
    bold, rest = summary(readme)
    lines = [f"# {NAME}", "", f"> {plain(bold + ' ' + rest)}", ""]
    lines += [
        f"Read-only by default: {COUNTS['read']} of {COUNTS['total']} tools are registered until UNIFI_READ_ONLY=false. "
        "Requests go to api.ui.com, or in local mode (UNIFI_LOCAL_URL) only to the console, its certificate pinned; "
        "UNIFI_DEMO=true answers from a made-up network with no key. Wi-Fi passphrases and guest passwords come back as [REDACTED].",
        "",
        f"Made by ry-ops: {BRAND_URL}. Started as a fork of zcking/mcp-server-unifi: {UPSTREAM}",
        "",
        "## Site",
        "",
        f"- [Landing page]({SITE}): what it does, how it reaches the console, the toolbox, safety, review tiers, setup, FAQ",
        f"- [Every tool]({SITE}tools/): all {len(tools())} tools by API, with each HTTP call",
        f"- [tools.json]({SITE}tools.json): the same list as JSON",
        f"- [llms-full.txt]({SITE}llms-full.txt): what it does, safety, setup, FAQ and every tool in one file",
        f"- [agent-card.json]({SITE}agent-card.json): the A2A agent card",
        "",
        "## Docs",
        "",
    ]
    lines += [f"- [{t}]({RAW}{p}): {d}" for t, p, d in DOCS]
    lines += ["", "## FAQ", ""]
    lines += [f"- {q} {plain(a)}" for q, a in faq(readme)]
    lines += ["", "## Optional", "", f"- [Releases]({REPO}/releases)", f"- [ry-ops.dev]({BRAND_URL}): the author's site", ""]
    return "\n".join(lines)


def llms_full(readme: str, ver: str, rows: list[dict]) -> str:
    bold, rest = summary(readme)
    out = [f"# {NAME} {ver}", "", f"> {plain(bold + ' ' + rest)}", ""]
    out += [f"Site: {SITE}", f"Source: {REPO}", f"Author: ry-ops, {BRAND_URL}", ""]
    out += ["## What it does", ""]
    out += [f"- {t}: {plain(d)}" for t, d in bullets(section(readme, "What it does"))]
    out += ["", "## Safety", ""]
    out += [f"- {plain(t)}: {plain(d)}" for t, d in bullets(section(readme, "Safety"))]
    tier_intro, tier_rows = tiers()
    out += ["", "## Review tiers", "", plain(tier_intro), ""]
    out += [f"- {plain(a)}: {plain(b)}" for a, b in tier_rows[1:]]
    out += ["", "## Setup", ""]
    _, steps = setup(readme)
    out += [f"{i}. {t}: {p}" for i, (t, _, _, p) in enumerate(steps, 1)]
    out += ["", "## FAQ", ""]
    for q, a in faq(readme):
        out += [f"### {q}", "", plain(a), ""]
    out += [
        "## Tools",
        "",
        "Kind is read, create (something harmless) or disrupt. Needs lists the settings a tool waits for; "
        "a tool with none is registered by default.",
        "",
    ]
    for api in APIS:
        mine = [r for r in rows if r["api"] == api]
        out += [f"### {API_TITLE[api]} ({len(mine)})", ""]
        for r in mine:
            extra = f"; {r['method']} {r['path']}" if r["method"] else ""
            needs = f"; needs {', '.join(r['needs'])}" if r["needs"] else ""
            out.append(f"- {r['name']} ({r['kind']}{extra}{needs}): {r['summary']}")
        out.append("")
    return "\n".join(out)


def page_404() -> str:
    base = "/unifi-mcp-server/"
    top = head(
        title=f"Not found · {NAME}", desc="This page doesn't exist.", url=SITE + "404.html", depth=0,
        graph=site_nodes("Not found"), og_alt=NAME, robots="noindex",
    )  # fmt: skip
    # GitHub serves 404.html for any missing path, so its links must not be relative.
    top = re.sub(r'(href|src)="(?!https?:|#|/)([^"]+)"', lambda m: f'{m.group(1)}="{base}{m.group(2)}"', top)
    top = top.replace("url(fonts/", f"url({base}fonts/")
    return f"""{top}
<body>
<main id="main" class="hero"><div class="wrap">
<span class="run"><b>404</b> / <a href="{BRAND_URL}">ry-ops</a> / {NAME}</span>
<h1>That page isn't here.</h1>
<p class="lede">Try the <a href="{base}">home page</a>, the <a href="{base}tools/">tool list</a> or the <a href="{REPO}">repository</a>.</p>
</div></main>
</body>
</html>
"""


# --- Social card ---------------------------------------------------------------------------------


def og_stamp() -> dict:
    return {"total": COUNTS["total"], "read": COUNTS["read"], "all": len(tools())}


def draw_og() -> None:
    """Redraw site/og.png from the social card SVG. Needs rsvg-convert (librsvg2-bin)."""
    rsvg = shutil.which("rsvg-convert")
    assert rsvg, "install rsvg-convert (librsvg2-bin) to draw the social card"
    s = og_stamp()
    svg = art.social_card(
        [(s["total"], "tools by default"), (s["read"], "only read, out of the box"), (s["all"], "with every optional API")]
    )
    subprocess.run([rsvg, "-w", "1200", "-h", "630", "-o", str(HERE / "og.png")], input=svg.encode(), check=True)
    (HERE / "og.json").write_text(json.dumps(s) + "\n")


# --- Build ---------------------------------------------------------------------------------------


def build(out: Path) -> None:
    readme = (ROOT / "README.md").read_text()
    ver = version()
    rows = tools()
    if out.exists():
        shutil.rmtree(out)
    (out / "tools").mkdir(parents=True)
    shutil.copytree(HERE / "fonts", out / "fonts")
    for name in ("site.js", "og.png", "ry-ops.png"):
        shutil.copy(HERE / name, out / name)
    shutil.copy(HERE / "ry-ops.svg", out / "favicon.svg")
    shutil.copy(ROOT / "docs" / "agent-card.json", out / "agent-card.json")
    (out / "index.html").write_text(landing(readme, ver, rows))
    (out / "tools" / "index.html").write_text(tools_page(ver, rows))
    (out / "404.html").write_text(page_404())
    (out / "tools.json").write_text(
        json.dumps({"name": NAME, "version": ver, "site": SITE, "counts": COUNTS, "tools": rows}, indent=1) + "\n"
    )
    (out / "llms.txt").write_text(llms_txt(readme))
    (out / "llms-full.txt").write_text(llms_full(readme, ver, rows))
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}sitemap.xml\n")
    today = date.today().isoformat()
    urls = "".join(f"  <url><loc>{u}</loc><lastmod>{today}</lastmod></url>\n" for u in (SITE, SITE + "tools/"))
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'
    )
    (out / ".nojekyll").write_text("")


if __name__ == "__main__":
    if sys.argv[1:] == ["--og"]:
        draw_og()
        print("drew", HERE / "og.png")
    else:
        target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site"
        build(target)
        print("built", target)
