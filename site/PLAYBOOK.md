# ry-ops project site playbook

How this site is built, and the bar every ry-ops project site on GitHub Pages has to clear.
m0n0 was the first benchmark and proxmox-mcp-server the second; this site adds to both.
Whichever site is newest is the benchmark for the next, so update the checklist below when a
site raises the bar.

## How this site works

- `site/build.py` writes the whole site into one folder (`_site` by default) with the Python
  standard library alone, so CI needs no `uv sync`. Words come from `README.md`,
  `docs/network-playbook.md` and `docs/live-test.svg`; numbers, HTTP calls and API versions come
  from the registry in `scripts/generate_tools.py`; tool summaries come from the docstrings in
  `unifi_mcp/tools.py`. The site can't say something the repository doesn't. If a heading or
  shape the builder reads changes, the build fails with its name instead of shipping a gap.
- `site/style.css` (inlined into each page), `site/site.js` (optional progressive enhancement,
  no dependencies), `site/art.py` (inline SVG art, icons, the social card) and `site/fonts/`
  (self-hosted variable fonts with their OFL licences).
- `site/og.png` is the social card. It shows tool counts but no version, so it only changes when
  the counts do. `python3 site/build.py --og` redraws it (needs `rsvg-convert`), and
  `tests/test_site.py` fails when its stamp in `site/og.json` no longer matches the registry.
- `.github/workflows/pages.yml` runs the site tests and builds on pull requests (download the
  `github-pages` artifact to look), and builds and deploys on pushes to `main`. `tests.yml` runs the site tests too, with the rest of the suite.
- Look locally: `python3 site/build.py /tmp/site && python3 -m http.server -d /tmp/site`.

## Design rules (ry-ops.dev style)

- Palette: ivory `#f2f0e9`, paper `#faf9f5`, clay `#e6dfd2`, ink `#161514`, stone, hairline
  rules, one accent (`#d9442a`, `#ff6a4d` in dark). Dark mode follows the system; the header
  toggle overrides it and is remembered.
- Type: Schibsted Grotesk for text, Source Serif 4 for ledes and quotes, JetBrains Mono for
  labels and code. Self-hosted, `font-display: swap`, the main face preloaded.
- Structure from m0n0: numbered runs (`000 / …`), 1px rules, one idea per band, alternating
  ivory and paper bands.
- Copy is first person singular. ry-ops is one person: "I", never "we" or "our".

## Benchmark checklist

Each new site meets every line, or says in its pull request why a line doesn't apply.

**Brand**
- [ ] The ry-ops mark, copied unchanged from ry-ops.dev (`public/logo-black.svg` in fabric-forge/blog),
      in the header linking to https://ry-ops.dev, in the footer with "ry-ops", and on the
      social card with "ry-ops.dev". It is drawn in `currentColor` so it follows the theme.
- [ ] The mark is the favicon and (`ry-ops.png`, 512 px) the apple-touch icon and JSON-LD logo.
- [ ] ry-ops is the `Organization` in JSON-LD (`url` https://ry-ops.dev, `logo`, `sameAs`
      GitHub), and the author and publisher of the app, the source code and each page.
- [ ] llms.txt and llms-full.txt name ry-ops and link https://ry-ops.dev.

**GitHub stars and sharing**
- [ ] Live star count from `api.github.com/repos/OWNER/REPO`, fetched in the browser with no
      token, cached in localStorage for an hour, in a slot whose width is reserved so nothing
      moves when the number arrives. If the API is unreachable the count is hidden and the
      button still works. Without JavaScript the button shows no empty slot.
- [ ] A "Star on GitHub" button in the header, in the hero and in the share row.
- [ ] Share links as plain intent URLs, nothing loaded until clicked: X, LinkedIn, Bluesky,
      Hacker News, Reddit, Copy link, and the native share sheet where the browser has one.
      No third-party scripts, widgets or trackers anywhere on the page.

**Motion and art**
- [ ] Original SVG art inline in the page, drawn with the page's CSS variables so it follows
      light and dark mode, telling a true story from the README (no invented features or numbers).
- [ ] The art's default styles are its final frame: with `prefers-reduced-motion`, the page's
      pause button, or a still render (the social card), every outcome is visible.
- [ ] A separate phone layout of the hero art, not a scaled-down desktop one.
- [ ] Motion has a purpose (a call travelling through checkpoints, a list arriving, a counter
      landing), pauses when off screen, and a visible "Pause motion" control stops all of it
      and is remembered.

**Answer engines (AEO)**
- [ ] Section headings are the questions people ask; the first paragraph under each answers it.
- [ ] One JSON-LD `@graph` per page with `@id`s that join up: WebSite, Organization, WebPage
      with BreadcrumbList, SoftwareApplication, SoftwareSourceCode, FAQPage and HowTo, plus
      CollectionPage with an ItemList on reference pages.
- [ ] Every FAQ answer and HowTo step in the JSON-LD is also visible on the page.
- [ ] `llms.txt` (short, with links), `llms-full.txt` (everything in one file) and a JSON export
      of the reference data (`tools.json` here).

**Search (SEO)**
- [ ] Unique title and description per page, canonical URL, `robots` meta, `theme-color` for
      light and dark, Open Graph and Twitter tags with a 1200x630 PNG card and its alt text.
- [ ] `sitemap.xml` with every page, `robots.txt` pointing at it, `.nojekyll`, a `404.html`
      marked `noindex` whose links work from any path.
- [ ] Deep links: every section and every reference item has a stable `id`.

**Added by unifi-mcp-server**
- [ ] A Content-Security-Policy meta on every page: scripts only from the site plus the hash of
      the one inline theme script, `connect-src` only `api.github.com` (for the star count),
      no objects, no forms. A test checks the hash matches the script.
- [ ] `speakable` on the WebPage, pointing at the summary and the first answers.
- [ ] Copy is taken from the README's own sentences wherever it states a fact (FAQ answers
      included), so the site and the README can't drift apart in wording either.
- [ ] Credit for upstream work (a fork's original author) and a trademark line when the
      project works with someone else's product.
- [ ] A test for no third-party `src`, page weight, one inline script, first-person copy and
      a meta description short enough to show in full (160 characters).

**Quality**
- [ ] Generated from the repository, with a test that fails when the site and the repository
      disagree (version, summary, FAQ, steps, counts, social card stamp, links, anchors).
- [ ] Accessible: skip link, landmarks, one `h1`, labelled SVG (`role="img"`, title, desc),
      visible focus, tables that stack on phones, nothing conveyed by colour alone.
- [ ] Fast: no framework, CSS inlined, one small deferred script, self-hosted fonts, no
      external requests before first paint except fonts from the same origin.
- [ ] Desktop and phone screenshots in the pull request.
- [ ] **The footer's about text names Ryan and reads for people who don't write code.** It opens
      "Hi, I'm Ryan", says ry-ops is the name I make things under, says in plain words what the
      project does (and, where someone else makes the product it works with, that they don't make
      this one), and points to ry-ops.dev. No jargon: not "push to main", "drift", "repository",
      "README", "registry", "fork" or "in the open"; "rebuilds itself every time I make a change"
      says the same thing. Say "free" only where the project has an open licence. A test checks the
      name, ry-ops.dev and the banned words. (Carried over from m5stack-lab/Liner.)

## What this site added over proxmox-mcp-server

- A settings preview: chips for `UNIFI_READ_ONLY`, `UNIFI_APIS` and the one opt-in light the
  tools that `main._registered` would register, count them by risk and write the env lines to
  paste. A test checks the tiles carry the same data the rule uses.
- The tool reference shows each tool's HTTP call with a link to UniFi's own docs, filters by
  API as well as by risk, and groups rows by API section.
- A terminal replay of the repository's recorded live test (parsed from `docs/live-test.svg`),
  a release timeline from the README roadmap and the network playbook's review tiers.
- `agent-card.json` published next to the pages and linked as an alternate.
- A Content-Security-Policy, `speakable`, view transitions between pages, fork credit and a
  trademark line.
- A stdlib-only builder, so the Pages workflow needs nothing but Python.
