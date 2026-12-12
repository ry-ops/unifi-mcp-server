"""Offline tests for the project site that site/build.py makes for GitHub Pages.

Run with: python3 -m unittest tests.test_site -v (stdlib only; no network)
"""
import base64, hashlib, html, json, re, sys, tempfile, unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site"))
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402  (site/build.py)
import generate_tools as G  # noqa: E402

PAGES = ("index.html", "tools/index.html", "404.html")


class _Doc(HTMLParser):
    """Collects what the checks need: ids, links, sources, h3 text and JSON-LD blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids, self.hrefs, self.srcs, self.h3, self.ld, self.metas = set(), [], [], [], [], {}
        self.tiles, self.rows = [], []
        self._h3 = self._ld = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "a" and "href" in a:
            self.hrefs.append(a["href"])
        if tag == "link" and "href" in a:
            self.hrefs.append(a["href"])
        if tag in ("script", "img", "iframe", "source", "embed") and a.get("src"):
            self.srcs.append(a["src"])
        if tag == "meta":
            self.metas[a.get("name") or a.get("property") or a.get("http-equiv")] = a.get("content")
        if tag == "rect" and "t" in (a.get("class") or "").split():
            self.tiles.append(a)
        if tag == "tr" and "data-k" in a:
            self.rows.append(a)
        if tag == "h3":
            self._h3 = ""
        if tag == "script" and a.get("type") == "application/ld+json":
            self._ld = ""

    def handle_endtag(self, tag):
        if tag == "h3" and self._h3 is not None:
            self.h3.append(" ".join(self._h3.split()))
            self._h3 = None
        if tag == "script" and self._ld is not None:
            self.ld.append(json.loads(self._ld))
            self._ld = None

    def handle_data(self, data):
        if self._h3 is not None:
            self._h3 += data
        if self._ld is not None:
            self._ld += data


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "_site"
        build.build(cls.out)
        cls.docs = {}
        for page in PAGES:
            d = _Doc()
            d.feed((cls.out / page).read_text())
            cls.docs[page] = d
        cls.tools = json.loads((cls.out / "tools.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def graph(self, page):
        d = self.docs[page]
        self.assertEqual(len(d.ld), 1, f"{page}: one JSON-LD block")
        return {n["@type"]: n for n in d.ld[0]["@graph"]}

    def test_files(self):
        for name in (*PAGES, "tools.json", "llms.txt", "llms-full.txt", "robots.txt", "sitemap.xml",
                     ".nojekyll", "og.png", "ry-ops.png", "favicon.svg", "site.js", "agent-card.json"):
            self.assertTrue((self.out / name).exists(), name)
        self.assertEqual((self.out / "og.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_structured_data(self):
        g = self.graph("index.html")
        app = g["SoftwareApplication"]
        self.assertEqual(app["softwareVersion"], build.version())
        self.assertEqual(g["Organization"]["url"], "https://ry-ops.dev")
        self.assertEqual(app["author"]["@id"], build.ORG_ID)
        self.assertIn("speakable", g["WebPage"])
        questions = [q["name"] for q in g["FAQPage"]["mainEntity"]]
        for q in questions:
            self.assertIn(q, self.docs["index.html"].h3, "every FAQ question is on the page")
        for step in g["HowTo"]["step"]:
            self.assertIn(step["url"].split("#")[1], self.docs["index.html"].ids)
        tools = self.graph("tools/index.html")["CollectionPage"]["mainEntity"]
        self.assertEqual(tools["numberOfItems"], len(self.tools["tools"]))

    def test_meta(self):
        for page in ("index.html", "tools/index.html"):
            m = self.docs[page].metas
            self.assertTrue(m["og:image"].startswith(build.SITE), page)
            self.assertEqual(m["twitter:card"], "summary_large_image")
            self.assertLessEqual(len(m["description"]), 160, page)

    def test_links_resolve(self):
        for page, d in self.docs.items():
            base = (self.out / page).parent
            for href in d.hrefs:
                if href.startswith(("http:", "https:", "mailto:")):
                    continue
                if page == "404.html":
                    self.assertTrue(href.startswith("/unifi-mcp-server/"), href)
                    href = href.removeprefix("/unifi-mcp-server/") or "index.html"
                    target, frag = (self.out / href.split("#")[0]), ""
                else:
                    path, _, frag = href.partition("#")
                    target = (base / path) if path else (self.out / page)
                target = target.resolve()
                if target.is_dir():
                    target = target / "index.html"
                self.assertTrue(target.exists(), f"{page}: {href}")
                if frag and target.suffix == ".html":
                    rel = str(target.relative_to(self.out.resolve()))
                    self.assertIn(frag, self.docs[rel].ids, f"{page}: #{frag}")

    def test_no_third_party_code(self):
        for page, d in self.docs.items():
            for src in d.srcs:
                self.assertFalse(re.match(r"(https?:)?//", src), f"{page}: {src}")

    def test_csp_allows_the_theme_script(self):
        digest = base64.b64encode(hashlib.sha256(build.THEME_JS.encode()).digest()).decode()
        for page in PAGES:
            text = (self.out / page).read_text()
            self.assertIn(f"<script>{build.THEME_JS}</script>", text)
            csp = self.docs[page].metas["Content-Security-Policy"]
            self.assertIn(f"'sha256-{digest}'", csp)
            self.assertIn("connect-src https://api.github.com", csp)
            self.assertEqual(text.count("<script>"), 1, f"{page}: one inline script")

    def test_page_weight(self):
        self.assertLess((self.out / "index.html").stat().st_size, 250_000)
        self.assertLess((self.out / "tools/index.html").stat().st_size, 350_000)

    def test_every_tool_listed(self):
        names = [t["name"] for t in self.tools["tools"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({r["id"] for r in self.docs["tools/index.html"].rows}, set(names))
        self.assertEqual(len(self.docs["index.html"].tiles), len(names))
        llms = (self.out / "llms-full.txt").read_text()
        for n in names:
            self.assertIn(f"\n- {n} (", llms)

    def test_counts_match_the_server(self):
        rows = self.tools["tools"]
        c = G.counts(build.REGISTRY)
        self.assertEqual(self.tools["counts"], c)
        default = build.registered(rows)
        self.assertEqual(len(default), sum(1 for r in rows if r["default"] and r["kind"] == "read"))
        writes = build.registered(rows, read_only=False)
        self.assertEqual(len(writes), c["total"])
        self.assertEqual(len(default), c["read"])
        everything = build.registered(rows, False, frozenset(build.OPTIONAL), frozenset({"UNIFI_PROTECT_ALLOW_MIC_DISABLE"}))
        self.assertEqual(len(everything), len(rows))
        self.assertEqual(build.og_stamp(), json.loads((ROOT / "site" / "og.json").read_text()),
                         "og.png is stale: run python3 site/build.py --og")

    def test_tiles_carry_the_registration_rule(self):
        rows = self.tools["tools"]
        tiles = self.docs["index.html"].tiles
        key = lambda d, k, a, o: (d[k], d[a], d.get(o) or "")  # noqa: E731
        self.assertEqual(sorted(key(t, "data-k", "data-api", "data-optin") for t in tiles),
                         sorted(key(r, "kind", "api", "opt_in") for r in rows))

    def test_agent_card_is_the_repo_copy(self):
        self.assertEqual((self.out / "agent-card.json").read_bytes(), (ROOT / "docs" / "agent-card.json").read_bytes())

    def test_crawler_files(self):
        sitemap = (self.out / "sitemap.xml").read_text()
        self.assertIn(f"<loc>{build.SITE}</loc>", sitemap)
        self.assertIn(f"<loc>{build.SITE}tools/</loc>", sitemap)
        self.assertIn(f"Sitemap: {build.SITE}sitemap.xml", (self.out / "robots.txt").read_text())
        llms = (self.out / "llms.txt").read_text()
        self.assertTrue(llms.startswith(f"# {build.NAME}\n\n> "))
        self.assertNotIn("&amp;", llms)

    def test_footer_about_is_plain(self):
        """The footer's about text names Ryan and reads for people who don't write code."""
        about = (self.out / "index.html").read_text().split('<div class="me">', 1)[1].split("</div>", 1)[0]
        text = html.unescape(re.sub(r"<[^>]+>", "", about))
        self.assertIn("Hi, I'm Ryan", text)
        self.assertIn("ry-ops.dev", text)
        self.assertIn("free for anyone to use under the MIT license", text)
        self.assertIn("doesn't make unifi-mcp-server", text)
        for word in ("push", "main", "drift", "repository", "repo", "README", "firmware", "commit", "deploy", "in the open", "registry", "fork"):
            self.assertNotRegex(text, rf"\b{re.escape(word)}\b", f"footer about uses jargon: {word!r}")

    def test_copy_says_i(self):
        text = html.unescape(re.sub(r"<[^>]+>", " ", (self.out / "index.html").read_text()))
        quoted = re.sub(r'"[^"]*"', "", text)
        self.assertIsNone(re.search(r"\b(we|our|We|Our)\b", quoted))

    def test_no_secrets_or_placeholders(self):
        for page in PAGES:
            text = (self.out / page).read_text()
            self.assertNotIn("TODO", text)
            self.assertNotIn("lorem", text.lower())


if __name__ == "__main__":
    unittest.main()
