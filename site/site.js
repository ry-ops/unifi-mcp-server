// unifi-mcp-server site. Small, dependency-free, and optional: every page reads fine without it.
(() => {
  const d = document, root = d.documentElement;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Light / dark toggle. The inline script in <head> applied a saved choice before paint.
  const t = d.querySelector(".toggle");
  if (t) {
    const dark = () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    const label = () => { t.setAttribute("aria-pressed", String(dark())); };
    label();
    t.addEventListener("click", () => {
      root.dataset.theme = dark() ? "light" : "dark";
      try { localStorage.setItem("theme", root.dataset.theme); } catch (e) {}
      label();
    });
  }

  // Reveal lists as they scroll in, run counters once, and pause art that is off screen.
  const count = el => {
    const end = +el.dataset.count;
    if (still || !end) { el.textContent = end.toLocaleString("en-US"); return; }
    const t0 = performance.now(), ms = 1100;
    const step = now => {
      const k = Math.min(1, (now - t0) / ms), v = Math.round(end * (1 - Math.pow(1 - k, 3)));
      el.textContent = v.toLocaleString("en-US");
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(es => es.forEach(e => {
      const el = e.target;
      if (el.classList.contains("art")) { el.classList.toggle("paused", !e.isIntersecting); return; }
      if (!e.isIntersecting) return;
      el.classList.add("in");
      if (el.dataset.count) count(el);
      io.unobserve(el);
    }), { rootMargin: "0px 0px -10% 0px" });
    d.querySelectorAll("[data-reveal],[data-count],.art").forEach(el => io.observe(el));
  } else {
    d.querySelectorAll("[data-reveal]").forEach(el => el.classList.add("in"));
  }

  // Settings preview in the toolbox. Lights the tiles of the tools main.py would register for
  // the chosen UNIFI_READ_ONLY, UNIFI_APIS and opt-in values (the same rule as main._registered),
  // and writes the env lines to paste.
  const cfg = d.querySelector(".config");
  if (cfg) {
    const tiles = [...d.querySelectorAll(".tiles .t")];
    const st = { ro: true, apis: new Set(), optin: new Set() };
    const press = (b, on) => b.setAttribute("aria-pressed", String(on));
    const apply = () => {
      const kc = { read: 0, create: 0, disrupt: 0 };
      let n = 0;
      tiles.forEach(t => {
        const k = t.dataset.k, api = t.dataset.api, oi = t.dataset.optin;
        const opt = d.querySelector(`[data-opt="${api}"]`);
        const on = !(st.ro && k !== "read") && !(opt && !st.apis.has(api)) && !(oi && !st.optin.has(oi));
        t.classList.toggle("off", !on);
        if (on) { n++; kc[k]++; }
      });
      const sum = cfg.querySelector(".sum b");
      sum.dataset.count = n; count(sum); delete sum.dataset.count;
      Object.keys(kc).forEach(k => { cfg.querySelector(`[data-kc="${k}"]`).textContent = kc[k]; });
      const lines = [`UNIFI_READ_ONLY=${st.ro}`, `UNIFI_APIS=${[...st.apis].join(",")}`];
      st.optin.forEach(v => lines.push(`${v}=true`));
      cfg.querySelector(".env code").textContent = lines.join("\n");
    };
    cfg.querySelectorAll("[data-ro]").forEach(b => b.addEventListener("click", () => {
      st.ro = b.dataset.ro === "true";
      cfg.querySelectorAll("[data-ro]").forEach(o => press(o, o === b));
      apply();
    }));
    cfg.querySelectorAll("[data-opt],[data-optin]").forEach(b => b.addEventListener("click", () => {
      const set = b.dataset.opt ? st.apis : st.optin, v = b.dataset.opt || b.dataset.optin;
      set.has(v) ? set.delete(v) : set.add(v);
      press(b, set.has(v));
      apply();
    }));
  }

  // Copy buttons on code blocks.
  if (navigator.clipboard) d.querySelectorAll("pre").forEach(pre => {
    const b = d.createElement("button");
    b.className = "copy"; b.type = "button"; b.textContent = "Copy";
    b.addEventListener("click", () => navigator.clipboard.writeText((pre.querySelector("code") || pre).textContent).then(() => {
      b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy"; }, 1600);
    }));
    pre.appendChild(b);
  });

  // Tool reference filter: search box plus kind chips. The URL hash keeps working as a deep link.
  const q = d.getElementById("q");
  if (q) {
    const rows = [...d.querySelectorAll(".tools tbody tr[data-k]")];
    const kinds = [...d.querySelectorAll("[data-kind]")];
    const apis = [...d.querySelectorAll("[data-fapi]")];
    const out = d.querySelector(".count"), none = d.querySelector(".none");
    const apply = () => {
      const words = q.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
      const kind = (kinds.find(k => k.getAttribute("aria-pressed") === "true") || {}).dataset?.kind || "";
      const api = (apis.find(k => k.getAttribute("aria-pressed") === "true") || {}).dataset?.fapi || "";
      let n = 0;
      rows.forEach(r => {
        const hit = words.every(w => r.dataset.text.includes(w)) && (!kind || r.dataset.k === kind) && (!api || r.dataset.api === api);
        r.hidden = !hit; n += hit;
      });
      d.querySelectorAll(".tools tr.grp").forEach(g => {
        let r = g.nextElementSibling, any = false;
        while (r && !r.classList.contains("grp")) { any = any || !r.hidden; r = r.nextElementSibling; }
        g.hidden = !any;
      });
      d.querySelectorAll(".area").forEach(s => { s.hidden = !s.querySelector("tbody tr[data-k]:not([hidden])"); });
      out.textContent = n === rows.length ? `${n} tools` : `${n} of ${rows.length} tools`;
      none.style.display = n ? "none" : "block";
    };
    q.addEventListener("input", apply);
    [kinds, apis].forEach(group => group.forEach(k => k.addEventListener("click", () => {
      group.forEach(o => o.setAttribute("aria-pressed", String(o === k)));
      apply();
    })));
    const p = new URLSearchParams(location.search).get("q");
    if (p) { q.value = p; apply(); }
  }
  // Live star count: public GitHub API, no token, cached for an hour. The number has a reserved
  // slot, so nothing moves when it arrives; if the API is unreachable the buttons just say Star.
  const starEls = d.querySelectorAll("[data-stars]");
  if (starEls.length) {
    const repo = starEls[0].dataset.stars, key = "stars:" + repo;
    const fmt = n => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/, "") + "k" : String(n);
    const show = n => starEls.forEach(el => {
      el.textContent = fmt(n);
      el.setAttribute("aria-label", `${n.toLocaleString("en-US")} stars`);
    });
    let cached = null;
    try { cached = JSON.parse(localStorage.getItem(key) || "null"); } catch (e) {}
    if (cached && typeof cached.n === "number") show(cached.n);
    if (!cached || Date.now() - cached.t > 36e5) {
      fetch("https://api.github.com/repos/" + repo, { headers: { Accept: "application/vnd.github+json" } })
        .then(r => r.ok ? r.json() : Promise.reject(r.status))
        .then(j => {
          if (typeof j.stargazers_count !== "number") return;
          show(j.stargazers_count);
          try { localStorage.setItem(key, JSON.stringify({ n: j.stargazers_count, t: Date.now() })); } catch (e) {}
        })
        .catch(() => { if (!cached) root.classList.add("nostars"); });
    }
  }

  // Share: native share sheet where the browser has one, and copy link everywhere.
  if (navigator.share) root.classList.add("can-share");
  d.querySelectorAll(".share .native").forEach(b => b.addEventListener("click", () => {
    navigator.share({ title: d.title, url: b.dataset.url }).catch(() => {});
  }));
  d.querySelectorAll(".share .copylink").forEach(b => b.addEventListener("click", () => {
    if (!navigator.clipboard) return;
    navigator.clipboard.writeText(b.dataset.url).then(() => {
      b.textContent = "Link copied"; setTimeout(() => { b.textContent = "Copy link"; }, 1600);
    });
  }));

  // Pause all motion. Saved, so it stays paused on the next visit.
  const mo = d.querySelector(".motion");
  if (mo) {
    const sync = () => {
      const off = root.classList.contains("still");
      mo.setAttribute("aria-pressed", String(off));
      mo.textContent = off ? "Play motion" : "Pause motion";
    };
    sync();
    mo.addEventListener("click", () => {
      root.classList.toggle("still");
      try { localStorage.setItem("motion", root.classList.contains("still") ? "off" : "on"); } catch (e) {}
      sync();
    });
  }
})();
