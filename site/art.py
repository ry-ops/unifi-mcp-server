"""Inline SVG artwork for the site: the hero (wide and phone layouts), the cloud route, the
toolbox tiles, the social card, the ry-ops mark and the safety icons.

The hero tells three true stories from the README on a 15-second loop:
"Is anything on my network offline?" passes every checkpoint, travels through api.ui.com and the
cloud connector, and finds the laundry access point offline; "Power-cycle port 7 on the office
switch" (write mode) is held at the guards, which list the access points that would go offline
and wait for a confirm_impact code; "Audit my network's security" passes and comes back with the
tier the site meets. Colours come from the page's CSS variables (style.css), so the art follows
light and dark mode. With no animation (reduced motion, the pause button, or a still render for
the social card) the default styles show the last frame: all three outcomes at once.
"""

from __future__ import annotations

import re
from html import escape
from pathlib import Path

MONO_ADV = 0.6  # JetBrains Mono advance width, in em


def pill_width(label: str, size: float) -> float:
    return len(label) * size * MONO_ADV + size * 1.3


def _pill(x: float, y: float, label: str, *, size: float, cls: str, anim: str, dx: float = 0, dy: float = 0) -> str:
    w, h = pill_width(label, size), size * 2
    return (
        f'<g class="pill {cls} {anim}" style="--dx:{dx:g}px;--dy:{dy:g}px">'
        f'<rect x="{x:g}" y="{y - h / 2:g}" width="{w:g}" height="{h:g}" rx="{h / 2:g}"/>'
        f'<text x="{x + w / 2:g}" y="{y + size * 0.36:g}" text-anchor="middle" style="font-size:{size:g}px">{escape(label)}</text></g>'
    )


def _note(x: float, y: float, text: str, cls: str, anim: str, size: float = 11) -> str:
    w = len(text) * size * MONO_ADV + 10
    return (
        f'<g class="{anim}"><rect x="{x - 5:g}" y="{y - size:g}" width="{w:g}" height="{size * 1.6:g}" rx="3" style="fill:var(--panel)"/>'
        f'<text x="{x:g}" y="{y:g}" class="note {cls}" style="font-size:{size:g}px">{escape(text)}</text></g>'
    )


def _dots(w: int, h: int, pid: str) -> str:
    return (
        f'<defs><pattern id="{pid}" width="16" height="16" patternUnits="userSpaceOnUse">'
        '<circle cx="1" cy="1" r="1" style="fill:var(--rule)"/></pattern></defs>'
        f'<rect width="{w}" height="{h}" fill="url(#{pid})"/>'
    )


def _cloud(cx: float, cy: float, s: float = 1, label: str = "api.ui.com", size: float = 12.5) -> str:
    """A cloud outline centred on (cx, cy), about 150 x 64 at s=1, with a label inside."""
    d = (
        "M-52 22h104a24 24 0 0 0 2-48a30 30 0 0 0-56-10a22 22 0 0 0-38 12a22 22 0 0 0-12 46z"
    )
    return (
        f'<g transform="translate({cx:g} {cy:g}) scale({s:g})"><path class="cloud" d="{d}"/></g>'
        f'<text x="{cx:g}" y="{cy + 8 * s:g}" text-anchor="middle" class="mono" style="font-size:{size:g}px;font-weight:600">{escape(label)}</text>'
    )


def _device(x: float, y: float, w: float, h: float, name: str, *, cls: str = "", led: str = "led") -> str:
    return (
        f'<g class="dev {cls}"><rect class="box" x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"/>'
        f'<text x="{x + 10:g}" y="{y + h / 2 + 4:g}" class="mono" style="font-size:11px">{escape(name)}</text>'
        f'<circle class="{led}" cx="{x + w - 11:g}" cy="{y + h / 2:g}" r="3.5"/></g>'
    )


# --- hero ----------------------------------------------------------------------------------------

PROMPTS = [
    (["Is anything on my network", "offline?"], "read-only mode, the default"),
    (["Power-cycle port 7 on the", "office switch."], "write mode: UNIFI_READ_ONLY=false"),
    (["Audit my network's security.", "Does it meet Recommended?"], "read-only mode, the default"),
]
CALLS = ("get_site_status", "execute_port_action", "audit_network")
NOTES = (
    "laundry-ap: offline",
    "held: 2 APs would go offline",
    "meets Essentials · 8 gaps to Recommended",
)

ALT = (
    "Three requests travel from an assistant through unifi-mcp-server, then api.ui.com and UniFi's cloud "
    "connector, to a site with a gateway, two switches and three access points. Each call passes three "
    "checkpoints inside the server: read-only mode, the guards and the host check that only allows api.ui.com. "
    "get_site_status passes them all and finds laundry-ap offline. execute_port_action, asked to power-cycle "
    "port 7 on the office switch in write mode, is held at the guards: two access points uplink through that "
    "switch, so it lists them and waits for a confirm_impact code. audit_network passes and reports that the "
    "site meets Essentials with 8 gaps to Recommended. Wi-Fi passphrases come back as [REDACTED]."
)


def _site(o: list, x0: float = 748) -> None:
    """The site on the right of the wide hero: gateway, two switches, three APs, some clients."""
    gx, sw = x0 + 12, 92
    o.append(_device(gx, 96, 168, 38, "gateway · console"))
    core, office = (x0, 186), (x0 + 104, 186)
    o.append(f'<path class="link" d="M{gx + 84:g} 134V160H{core[0] + 46:g}V{core[1]:g}M{gx + 84:g} 160H{office[0] + 46:g}V{office[1]:g}"/>')
    o.append(_device(core[0], core[1], sw, 34, "core-sw"))
    o.append(_device(office[0], office[1], sw, 34, "office-sw"))
    # access points
    o.append(f'<path class="link" d="M{core[0] + 46:g} 220V270M{office[0] + 46:g} 220V270M{office[0] + sw - 6:g} 220V236H{office[0] + sw + 8:g}V336H{office[0] + sw:g}"/>')
    o.append(_device(core[0], 270, sw, 32, "hall-ap"))
    o.append(_device(office[0], 270, sw, 32, "office-ap"))
    o.append(
        f'<g class="down"><rect class="halo" x="{office[0] - 4:g}" y="316" width="{sw + 8:g}" height="40" rx="10"/>'
        + _device(office[0], 320, sw, 32, "laundry-ap", cls="off", led="led off")
        + "</g>"
    )
    # wireless clients under the hall AP: dashed arcs and small chips, no numbers
    for i in range(4):
        cx = core[0] + 12 + i * 22
        o.append(f'<path class="air" d="M{core[0] + 46:g} 302L{cx + 6:g} 336"/><rect class="client" x="{cx:g}" y="336" width="14" height="10" rx="2"/>')
    o.append(f'<text x="{core[0]:g}" y="366" class="mono dim" style="font-size:10px">clients</text>')


def hero_wide(title_id: str = "hw-t", desc_id: str = "hw-d") -> str:
    W, H = 960, 540
    lanes = [168, 290, 412]
    o = [_dots(W, H, "hw-dots")]
    lab = 'class="mono dim" style="font-size:11px;letter-spacing:.08em"'
    o.append(f'<text x="32" y="58" {lab}>YOU, TO YOUR ASSISTANT</text>')
    o.append(f'<text x="560" y="58" {lab}>UNIFI CLOUD</text>')
    o.append(f'<text x="748" y="58" {lab}>YOUR SITE</text>')

    for i, (y, (lines, tag)) in enumerate(zip(lanes, PROMPTS, strict=True), start=1):
        o.append(f'<rect class="bubble a-b{i}" x="32" y="{y - 44}" width="262" height="88" rx="16"/>')
        o.append(f'<text x="48" y="{y - 14}" style="font-size:14.5px">{escape(lines[0])}</text>')
        o.append(f'<text x="48" y="{y + 6}" style="font-size:14.5px">{escape(lines[1])}</text>')
        o.append(f'<text x="48" y="{y + 30}" class="mono dim" style="font-size:10px">{escape(tag)}</text>')
        o.append(f'<path class="wire" d="M294 {y}H330M530 {y}H570"/>')

    # the server and its three checkpoints
    o.append('<rect class="card" x="330" y="96" width="200" height="390" rx="18"/>')
    o.append('<text x="430" y="124" text-anchor="middle" class="mono" style="font-size:12.5px;font-weight:600">unifi-mcp-server</text>')
    o.append('<path class="hair" d="M346 138H514"/>')
    for name, x, anim in (("read-only", 370, ""), ("guards", 430, " a-g2"), ("api.ui.com", 490, "")):
        o.append(f'<rect class="slab{anim}" x="{x - 4}" y="146" width="8" height="282" rx="4"/>')
        o.append(f'<text x="{x}" y="474" text-anchor="middle" class="mono dim" style="font-size:10px">{name}</text>')
    for y in lanes:
        o.append(f'<path class="hair" d="M330 {y}H530"/>')

    # one trunk up to the cloud, then the cloud connector down to the console
    o.append(f'<path class="wire" d="M570 {lanes[2]}V128"/>')
    o.append(_cloud(632, 104, 1, "api.ui.com"))
    o.append('<path class="wire" d="M700 104H760"/>')
    o.append('<text x="596" y="160" class="mono dim" style="font-size:10px">cloud connector → console</text>')
    _site(o)

    size, start = 11, 236
    o.append(_pill(start, lanes[0], CALLS[0], size=size, cls="", anim="a-p1", dx=566 - start - pill_width(CALLS[0], size)))
    o.append(_pill(start, lanes[1], CALLS[1], size=size, cls="no", anim="a-p2", dx=424 - start - pill_width(CALLS[1], size)))
    o.append(_pill(start, lanes[2], CALLS[2], size=size, cls="", anim="a-p3", dx=566 - start - pill_width(CALLS[2], size)))
    # the packet that rides the trunk, the cloud and the connector to the device it asks about
    o.append(
        '<circle class="packet a-r" r="5" style="offset-path:path(\'M570 168V128C570 104 600 82 632 82C664 82 690 96 700 104'
        'H760V160H944V186V236H952V336H944\')"/>'
    )
    o.append(_note(760, 384, NOTES[0], "acc", "a-n1"))
    o.append(_note(300, lanes[1] + 38, NOTES[1], "acc", "a-n2"))
    o.append(_note(282, lanes[2] + 38, NOTES[2], "okf", "a-n3"))
    o.append(
        '<text x="480" y="512" text-anchor="middle" class="mono dim" style="font-size:11px">'
        "one API key · api.ui.com, or only your console in local mode · passphrases come back [REDACTED]</text>"
    )
    return _svg(W, H, "wide", title_id, desc_id, "".join(o))


def hero_narrow(title_id: str = "hn-t", desc_id: str = "hn-d") -> str:
    W, H = 340, 618
    o = [_dots(W, H, "hn-dots")]
    o.append('<text x="12" y="28" class="mono dim" style="font-size:10.5px;letter-spacing:.06em">EVERY CALL PASSES THREE CHECKPOINTS:</text>')
    o.append('<text x="12" y="46" class="mono" style="font-size:10.5px">read-only › guards › api.ui.com only</text>')
    stories = [  # (call, pill class, stop x, slab lit, target name, target class, note class)
        (CALLS[0], "", 234, None, "laundry-ap", "off", "acc"),
        (CALLS[1], "no", 186, 1, "office-sw", "", "acc"),
        (CALLS[2], "", 234, None, "gateway", "", "okf"),
    ]
    size = 10.5
    for i, ((lines, tag), (label, cls, stop, lit, target, tcls, ncls)) in enumerate(zip(PROMPTS, stories, strict=True), start=1):
        y0 = 62 + (i - 1) * 184
        one = len(" ".join(lines)) <= 40
        o.append(f'<rect class="bubble a-b{i}" x="4" y="{y0}" width="332" height="172" rx="16"/>')
        if one:
            o.append(f'<text x="18" y="{y0 + 28}" style="font-size:14.5px">{escape(" ".join(lines))}</text>')
        else:
            o.append(f'<text x="18" y="{y0 + 28}" style="font-size:14.5px">{escape(lines[0])}</text>')
            o.append(f'<text x="18" y="{y0 + 46}" style="font-size:14.5px">{escape(lines[1])}</text>')
        ty = y0 + (46 if one else 64)
        o.append(f'<text x="18" y="{ty}" class="mono dim" style="font-size:9.5px">{escape(tag)}</text>')
        fy = ty + 46
        o.append(f'<rect class="card" x="120" y="{fy - 30}" width="110" height="60" rx="10"/>')
        for k, sx in enumerate([146, 175, 204]):
            anim = " a-g2" if lit is not None and k == lit else ""
            o.append(f'<rect class="slab{anim}" x="{sx - 3}" y="{fy - 22}" width="6" height="44" rx="3"/>')
        o.append(_device(238, fy - 16, 98, 32, target, cls=tcls, led="led off" if tcls else "led"))
        o.append(_pill(12, fy, label, size=size, cls=cls, anim=f"a-p{i}", dx=stop - 12 - pill_width(label, size)))
        o.append(_note(18, y0 + 156, NOTES[i - 1], ncls, f"a-n{i}", 10.5))
    return _svg(W, H, "narrow", title_id, desc_id, "".join(o))


def _svg(w: int, h: int, cls: str, title_id: str, desc_id: str, body: str, title: str = "How unifi-mcp-server answers three requests", desc: str = ALT) -> str:
    return (
        f'<svg class="art {cls}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{title_id} {desc_id}" '
        f'xmlns="http://www.w3.org/2000/svg"><title id="{title_id}">{escape(title)}</title>'
        f'<desc id="{desc_id}">{escape(desc)}</desc>{body}</svg>'
    )


# --- the hero's side picture ---------------------------------------------------------------------

HERO_SIDE_ASKS = [  # (route index, question): the same three scenes as the README's hero
    (0, "Is anything on my network offline?"),
    (1, "Find physical problems on my network."),
    (2, "Audit my network. Does it meet Recommended?"),
]


def hero_side(tools: list[str], total: int, playbooks: int, versions: list[tuple[str, str]]) -> str:
    """Beside the headline: a question, the server with its tools streaming past, three ways in, and the API
    versions the tools are built from. A 9-second loop lights one way in at a time; the still frame (reduced
    motion, the pause button) shows the first."""
    W, H = 480, 540
    o = [_dots(W, H, "hs-dots")]
    # the question, cycling
    o.append('<rect class="bubble" x="16" y="16" width="448" height="56" rx="16"/>')
    o.append('<text x="36" y="50" class="mono dim" style="font-size:11px">you ›</text>')
    for i, (_, q) in enumerate(HERO_SIDE_ASKS):
        o.append(f'<text class="hs-q hs-q{i}" x="82" y="50" style="font-size:15.5px">{escape(q)}</text>')
    o.append('<path class="wire hs-flow" d="M136 72V128"/>')
    # the server, with real tool names scrolling through a window
    o.append('<rect class="card hs-core" x="20" y="128" width="232" height="262" rx="18"/>')
    o.append('<text x="136" y="160" text-anchor="middle" class="mono" style="font-size:13px;font-weight:600">unifi-mcp-server</text>')
    o.append(f'<text x="136" y="186" text-anchor="middle" style="font-size:22px;font-weight:650">{total} tools</text>')
    o.append('<path class="hair" d="M40 202H232"/>')
    o.append('<clipPath id="hs-clip"><rect x="32" y="210" width="208" height="128"/></clipPath>')
    row, n = 18, len(tools)
    lines = "".join(f'<text x="44" y="{224 + k * row}" class="mono" style="font-size:11.5px">{escape(t)}</text>'
                    for k, t in enumerate(tools + tools))
    o.append(f'<g clip-path="url(#hs-clip)"><g class="hs-scroll" style="--hs-h:-{n * row}px">{lines}</g></g>')
    o.append('<rect class="hs-fade" x="32" y="210" width="208" height="128"/>')
    o.append('<path class="hair" d="M40 346H232"/>')
    o.append(f'<text x="136" y="368" text-anchor="middle" class="mono dim" style="font-size:11px">{playbooks} playbooks · read-only default</text>')
    # three ways in
    o.append('<text x="292" y="120" class="mono dim" style="font-size:10.5px;letter-spacing:.08em">THREE WAYS IN</text>')
    ways = [(170, "api.ui.com", "UniFi's cloud connector", "cloud"),
            (258, "your LAN", "console cert pinned", "lan"),
            (346, "demo network", "no key · nothing sent", "demo")]
    for i, (y, name, sub, kind) in enumerate(ways):
        d = f"M252 259C276 259 270 {y} 292 {y}"
        o.append(f'<path class="hair" d="{d}"/><path class="hs-w hs-w{i}" d="{d}"/>')
        o.append(f'<rect class="hs-n hs-n{i}{" demo" if kind == "demo" else ""}" x="292" y="{y - 30}" width="172" height="60" rx="12"/>')
        o.append(f'<text x="308" y="{y - 5}" class="mono" style="font-size:13.5px;font-weight:600">{escape(name)}</text>')
        o.append(f'<text x="308" y="{y + 15}" class="dim" style="font-size:12px">{escape(sub)}</text>')
        o.append(f'<circle class="hs-led hs-l{i}" cx="448" cy="{y - 10}" r="4"/>')
    # the versions every tool is built from
    o.append('<path class="hair" d="M20 418H460"/>')
    o.append('<text x="20" y="444" class="mono dim" style="font-size:10.5px;letter-spacing:.08em">BUILT ON UNIFI\'S CURRENT APIS · CHECKED WEEKLY</text>')
    x, y = 20, 458
    for name, v in versions:
        label = f"{name} v{v}"
        w = len(label) * 11 * MONO_ADV + 18
        if x + w > 462:
            x, y = 20, y + 32
        o.append(f'<g class="hs-ver"><rect x="{x:g}" y="{y}" width="{w:g}" height="24" rx="12"/>'
                 f'<text x="{x + 9:g}" y="{y + 16}" class="mono" style="font-size:11px">{escape(label)}</text></g>')
        x += w + 8
    alt = (f"You ask a question; unifi-mcp-server answers with its {total} tools, reaching the console through UniFi's "
           "cloud at api.ui.com, straight over your LAN with the console's certificate pinned, or a made-up demo "
           "network. Every tool is built from UniFi's current API specs: " + ", ".join(f"{a} v{b}" for a, b in versions) + ".")
    return _svg(W, H, "side", "hs-t", "hs-d", "".join(o), "One server, three ways in", alt)


# --- the route a call takes ----------------------------------------------------------------------

def _wrap(text: str, width: int) -> list[str]:
    """One line, or two split at the space nearest the middle."""
    if len(text) <= width:
        return [text]
    mid = len(text) // 2
    cut = min((i for i, ch in enumerate(text) if ch == " "), key=lambda i: abs(i - mid))
    return [text[:cut], text[cut + 1:]]


def route(stops: list[tuple[str, str]], network_version: str) -> str:
    """Wide and narrow drawings of the path every call takes, with a packet riding it."""
    alt = (
        "Every call goes from your MCP client to unifi-mcp-server, then over HTTPS to api.ui.com with your API key, "
        "through UniFi's cloud connector on the console, to the UniFi Network API "
        f"v{network_version}. There is no VPN and no console IP address in the path."
    )
    # wide: five stops on a line, the cloud in the middle
    W, H = 960, 206
    xs = [80, 280, 480, 680, 880]
    o = [_dots(W, H, "rt-dots")]
    o.append('<path class="track" d="M80 92H880"/>')
    o.append('<path class="wire" d="M80 92H880"/>')
    for i, ((name, sub), x) in enumerate(zip(stops, xs, strict=True)):
        if i == 2:
            o.append(_cloud(x, 84, 0.86, name, 12))
        else:
            w = max(118, len(name) * 7.6 + 28)
            o.append(f'<rect class="card" x="{x - w / 2:g}" y="72" width="{w:g}" height="40" rx="10"/>')
            o.append(f'<text x="{x}" y="97" text-anchor="middle" class="mono" style="font-size:12px;font-weight:600">{escape(name)}</text>')
        for k, line in enumerate(_wrap(sub, 26)):
            o.append(f'<text x="{x}" y="{140 + k * 17}" text-anchor="middle" class="dim" style="font-size:12.5px">{escape(line)}</text>')
    o.append('<text x="360" y="40" text-anchor="middle" class="mono dim" style="font-size:11px">HTTPS · X-API-KEY</text>')
    o.append('<text x="610" y="40" text-anchor="middle" class="mono dim" style="font-size:11px">UniFi\'s cloud connector</text>')
    o.append('<g class="nope"><text x="480" y="190" text-anchor="middle" class="mono" style="font-size:12px">no VPN · no console IP</text></g>')
    o.append('<circle class="packet a-route" r="6" style="offset-path:path(\'M80 92H880\')"/>')
    wide = _svg(W, H, "route wide", "rw-t", "rw-d", "".join(o), "The path every call takes", alt)
    # narrow: the same stops, top to bottom
    W, H = 340, 470
    o = [_dots(W, H, "rn-dots")]
    ys = [40, 130, 220, 310, 400]
    o.append('<path class="wire" d="M60 40V400"/>')
    for i, ((name, sub), y) in enumerate(zip(stops, ys, strict=True)):
        if i == 2:
            o.append(_cloud(60, y - 6, 0.62, "", 0))
            o.append(f'<text x="112" y="{y - 2}" class="mono" style="font-size:12px;font-weight:600">{escape(name)}</text>')
        else:
            o.append(f'<circle class="stop" cx="60" cy="{y}" r="9"/>')
            o.append(f'<text x="112" y="{y - 2}" class="mono" style="font-size:12px;font-weight:600">{escape(name)}</text>')
        o.append(f'<text x="112" y="{y + 18}" class="dim" style="font-size:12.5px">{escape(sub)}</text>')
    o.append('<circle class="packet a-route" r="5" style="offset-path:path(\'M60 40V400\')"/>')
    narrow = _svg(W, H, "route narrow", "rn-t", "rn-d", "".join(o), "The path every call takes", alt)
    return wide + narrow


# --- toolbox tiles -------------------------------------------------------------------------------

def tiles(groups: list[tuple[str, str, list[dict]]]) -> str:
    """One square per tool, grouped by API and coloured by what it can do. Each tile carries
    data-k (read, create, disrupt), data-api and data-optin, so site.js can show exactly what a
    given UNIFI_READ_ONLY / UNIFI_APIS setting registers. Tiles the defaults leave out start dimmed,
    so the drawing is right without JavaScript too."""
    W, per, step, size = 960, 40, 23.5, 18
    y, o = 8, []
    total = sum(len(g[2]) for g in groups)
    for gid, label, rows in groups:
        y += 22
        o.append(f'<text x="0" y="{y}" class="mono dim glabel" style="font-size:11.5px;letter-spacing:.06em">{escape(label.upper())} · {len(rows)}</text>')
        y += 10
        for i, r in enumerate(rows):
            x, yy = (i % per) * step, y + (i // per) * step
            opt = f' data-optin="{r["opt_in"]}"' if r.get("opt_in") else ""
            o.append(
                f'<rect class="t {r["kind"]}{"" if r["default"] else " off"}" x="{x:g}" y="{yy:g}" width="{size}" '
                f'height="{size}" rx="4" data-api="{gid}" data-k="{r["kind"]}"{opt} style="--i:{i}"><title>{escape(r["name"])}</title></rect>'
            )
        y += ((len(rows) - 1) // per + 1) * step + 6
    H = y + 4
    desc = (
        f"{total} squares, one per tool, grouped by API: the helpers, the Network API, Site Manager, and the optional "
        "Protect, InnerSpace and Mobility APIs. Each is coloured by whether it only reads, creates something harmless, "
        "or can disrupt the network. The controls above dim the tools a setting would leave unregistered."
    )
    return _svg(W, H, "tiles", "tl-t", "tl-d", "".join(o), "Every tool, by API and by what it can change", desc)


# --- social card ---------------------------------------------------------------------------------

LIGHT = {
    "--bg": "#f2f0e9", "--panel": "#faf9f5", "--clay": "#e6dfd2", "--clay2": "#d8cfbf", "--ink": "#161514",
    "--ink2": "#3d3c39", "--stone": "#5f5d57", "--rule": "#d8d4c9", "--accent": "#d9442a", "--accent-ink": "#b0331b",
    "--accent-wash": "#f6ddd3", "--ok": "#3f6b4a", "--ok-wash": "#dde9df",
}  # fmt: skip

SOCIAL_RULES = (
    "text{font-family:'Schibsted Grotesk',sans-serif;fill:var(--ink)}.mono{font-family:'JetBrains Mono',monospace}"
    ".dim{fill:var(--stone)}.acc{fill:var(--accent)}.okf{fill:var(--ok)}"
    ".card{fill:var(--panel);stroke:var(--ink);stroke-width:1}.hair{fill:none;stroke:var(--rule);stroke-width:1}"
    ".wire{fill:none;stroke:var(--clay2);stroke-width:1.2;stroke-dasharray:3 5}.link{fill:none;stroke:var(--stone);stroke-width:1}"
    ".air{fill:none;stroke:var(--clay2);stroke-dasharray:2 3}.client{fill:var(--clay)}"
    ".cloud{fill:var(--panel);stroke:var(--ink);stroke-width:1.2}.box{fill:var(--panel);stroke:var(--ink);stroke-width:1}"
    ".off .box{fill:var(--accent-wash);stroke:var(--accent);stroke-dasharray:4 3}.halo{fill:none;stroke:var(--accent);stroke-opacity:.35}"
    ".slab{fill:var(--clay)}.a-g2{fill:var(--accent)}.led{fill:var(--ok)}.led.off{fill:var(--accent)}"
    ".pill rect{fill:var(--ink)}.pill text{fill:var(--bg);font-family:'JetBrains Mono',monospace}"
    ".pill.no rect{fill:var(--accent)}.pill.no text{fill:#fff}.note{font-family:'JetBrains Mono',monospace}"
    ".bubble{fill:var(--bg);stroke:var(--rule)}.packet{display:none}"
)


def social_card(stats: list[tuple[int, str]]) -> str:
    """1200x630 still card for og:image, in the light palette with the colours written out, since
    link previews show a PNG with no page CSS around it. It carries no version number, so it only
    goes stale when the counts change; tests/test_site.py catches that."""
    art = hero_wide("og-t", "og-d")
    inner = art[art.index("</desc>") + 7 : art.rindex("</svg>")]
    # SVG 1.1 renderers ignore CSS transforms: bake the still frame's translate into each pill.
    inner = re.sub(
        r'<g class="pill ([^"]*)" style="--dx:([-\d.]+)px;--dy:([-\d.]+)px">',
        lambda m: f'<g class="pill {m.group(1)}" transform="translate({m.group(2)} {m.group(3)})">',
        inner,
    )
    body = (
        "<style>" + SOCIAL_RULES + "</style>"
        '<rect width="1200" height="630" fill="var(--bg)"/>'
        '<rect width="1200" height="8" fill="var(--accent)"/>'
        f'<g transform="translate(1088 42) scale(.3)"><path fill="var(--ink)" d="{RYOPS_PATH}"/></g>'
        '<text x="1070" y="80" text-anchor="end" class="mono" style="font-size:18px;letter-spacing:.4px">ry-ops.dev</text>'
        '<text x="64" y="80" class="mono dim" style="font-size:18px;letter-spacing:1.4px">RY-OPS / OPEN SOURCE / MIT</text>'
        '<text x="61" y="156" style="font-size:72px;font-weight:700;letter-spacing:-2.4px">unifi-mcp-server</text>'
        '<text x="64" y="206" class="dim" style="font-size:30px;font-weight:500">Ask your UniFi network anything.</text>'
        '<path d="M64 250H470" style="stroke:var(--ink);stroke-width:1"/>'
    )
    for i, (n, what) in enumerate(stats):
        y = 318 + i * 84
        body += f'<text x="62" y="{y}" style="font-size:58px;font-weight:700;letter-spacing:-2px">{n}</text>'
        body += f'<text x="182" y="{y - 8}" class="dim" style="font-size:23px">{escape(what)}</text>'
        body += f'<path d="M64 {y + 22}H470" class="hair"/>'
    body += (
        '<text x="64" y="590" class="mono" style="font-size:15px">cloud, LAN or demo · read-only by default</text>'
        '<g transform="translate(500 236) scale(.69)">'
        '<rect x="0" y="0" width="960" height="540" rx="24" style="fill:var(--panel);stroke:var(--rule)"/>'
        f"{inner}</g>"
    )
    # librsvg and most preview renderers don't resolve CSS variables: write the colours out.
    body = re.sub(r"var\(--([a-z0-9-]+)(?:,[^)]*)?\)", lambda m: LIGHT[f"--{m.group(1)}"], body)
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">{body}</svg>'


# --- small marks ---------------------------------------------------------------------------------

# The ry-ops mark, copied unchanged from ry-ops.dev (site/ry-ops.svg). Don't redraw it.
RYOPS_PATH = re.search(r' d="([^"]+)"', Path(__file__).with_name("ry-ops.svg").read_text()).group(1)
RYOPS_BOX = "0 0 163.493 180.469"


def ryops(cls: str = "mark", title: str = "") -> str:
    """The ry-ops mark in the current text colour, so it follows light and dark mode."""
    label = f'role="img" aria-label="{escape(title)}"' if title else 'aria-hidden="true"'
    return f'<svg class="{cls}" viewBox="{RYOPS_BOX}" {label} focusable="false"><path fill="currentColor" d="{RYOPS_PATH}"/></svg>'


SUN = (
    '<svg class="sun ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5"/>'
    '<path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>'
)
MOON = '<svg class="moon ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/></svg>'
STAR = (
    '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
    '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z"/></svg>'
)

# 44x44 line icons for the safety cards, one per README safety bullet, each with a small motion.
ICONS = {
    "readonly": '<g class="eye"><path d="M5 22s6-10 17-10 17 10 17 10-6 10-17 10S5 22 5 22z"/><circle class="a" cx="22" cy="22" r="4.5"/></g>',
    "change": '<path d="M22 6l17 30H5z"/><path class="a" d="M22 17v9"/><circle class="a blink" cx="22" cy="31" r="1.2"/>',
    "secrets": '<rect x="5" y="14" width="34" height="16" rx="4"/><g class="a mask"><path d="M12 19v6M9.4 20.5l5.2 3M9.4 23.5l5.2-3M22 19v6M19.4 20.5l5.2 3M19.4 23.5l5.2-3M32 19v6M29.4 20.5l5.2 3M29.4 23.5l5.2-3"/></g>',
    "reach": '<path d="M8 9h28v20H21l-7 6v-6H8z"/><g class="slide"><path class="a" d="M14 19h12M22 15l4 4-4 4"/></g>',
    "cut": '<path d="M5 22h11M28 22h11"/><g class="gap"><path class="a" d="M16 16l4 12M24 16l4 12"/></g><circle cx="5" cy="22" r="2"/><circle cx="39" cy="22" r="2"/>',
    "power": '<path d="M15 11a14 14 0 1 0 14 0"/><path class="a pulse" d="M22 6v14"/>',
    "orphan": '<path d="M10 12h24M17 12V8h10v4M13 12l2 24h14l2-24"/><path class="a tick" d="M18 19v10M22 19v10M26 19v10"/>',
    "physical": '<rect x="6" y="14" width="22" height="16" rx="3"/><path d="M28 19l10-5v16l-10-5"/><circle class="a blink" cx="13" cy="20" r="1.8"/>',
    "retry": '<g class="spin"><path d="M35 22a13 13 0 1 1-4-9.4"/><path d="M33 6v7h-7"/></g><circle class="a" cx="22" cy="22" r="2"/>',
    "host": '<path d="M12 30h21a8 8 0 0 0 1-15.9A11 11 0 0 0 13 15a8 8 0 0 0-1 15z"/><path class="a tick" d="M17 23l4 4 7-8"/>',
    "hints": '<path d="M9 12h26v20H9z"/><path d="M14 18h8M14 24h12"/><path class="a tick" d="M27 19l3 3 5-6"/>',
    "deps": '<path d="M8 10h12v10H8zM24 10h12v10H24zM16 26h12v10H16z"/><g class="scan"><path class="a" d="M5 22h34"/></g>',
    "release": '<path d="M6 14l16-8 16 8v16l-16 8-16-8z"/><path d="M6 14l16 8 16-8M22 22v16"/><path class="a tick" d="M27 29l3 3 6-7"/>',
    "keys": '<circle cx="14" cy="22" r="6"/><path d="M20 22h17M31 22v5M35 22v4"/><path class="a" d="M8 36L36 8"/>',
}


def icon(name: str) -> str:
    return f'<svg class="ico" viewBox="0 0 44 44" aria-hidden="true" focusable="false">{ICONS[name]}</svg>'


# Three small shields for the review tiers: one, two or three bands filled.
def tier_mark(level: int) -> str:
    bands = "".join(
        f'<path class="band{" a" if k < level else ""}" style="--k:{k}" d="M13 {30 - k * 7}h18"/>' for k in range(3)
    )
    return (
        '<svg class="ico tier" viewBox="0 0 44 44" aria-hidden="true" focusable="false">'
        f'<path d="M22 4l15 5v11c0 9.5-6.5 16-15 20C13.5 36 7 29.5 7 20V9z"/>{bands}</svg>'
    )
