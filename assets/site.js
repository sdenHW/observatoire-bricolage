/* Observatoire Bricolage : application (PWA), navigation, info-bulles, courbes et explorateur. */
(() => {
  const script = document.currentScript;
  const root = script?.dataset.root ?? "";

  // --- Application installable et hors connexion ------------------------------
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    addEventListener("load", () => {
      navigator.serviceWorker.register(root + "sw.js", { scope: root || "./" }).catch(() => {});
    });
  }
  const install = document.querySelector(".install");
  let deferred = null;
  addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();
    deferred = ev;
    if (install) install.hidden = false;
  });
  install?.addEventListener("click", async () => {
    if (!deferred) return;
    deferred.prompt();
    await deferred.userChoice.catch(() => {});
    deferred = null;
    install.hidden = true;
  });
  addEventListener("appinstalled", () => { if (install) install.hidden = true; });

  const state = document.querySelector(".offline-state");
  const net = () => { if (state) state.innerHTML = navigator.onLine ? "" : (state.dataset.icon || "") + "Hors connexion : version enregistrée"; };
  addEventListener("online", net);
  addEventListener("offline", net);
  net();

  // --- Thème : clair par défaut, sombre sur demande (mémorisé sur l'appareil) --------
  const toggle = document.querySelector(".theme-toggle");
  const applyTheme = (dark) => {
    if (dark) document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#1a2616" : "#ffffff");
    if (toggle) {
      toggle.setAttribute("aria-pressed", String(dark));
      toggle.querySelector("span").textContent = dark ? "Mode clair" : "Mode sombre";
    }
  };
  applyTheme(document.documentElement.dataset.theme === "dark");
  toggle?.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    try { dark ? localStorage.setItem("theme", "dark") : localStorage.removeItem("theme"); } catch (e) {}
    applyTheme(dark);
  });

  // --- Choix de la semaine -------------------------------------------------
  document.querySelector("#semaine")?.addEventListener("change", (ev) => { location.href = ev.target.value; });

  // --- Info-bulles : survol, focus clavier et toucher --------------------------
  const tip = document.querySelector(".tip");
  const show = (text, x, y) => {
    if (!tip) return;
    tip.textContent = text;
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.min(innerWidth - r.width - 8, Math.max(8, x + 14)) + "px";
    tip.style.top = (y + r.height + 24 > innerHeight ? y - r.height - 12 : y + 16) + "px";
  };
  const hide = () => { if (tip) tip.hidden = true; };
  document.addEventListener("pointermove", (ev) => {
    if (ev.target.closest?.(".linechart")) return;
    const el = ev.target.closest?.("[data-tip]");
    el ? show(el.dataset.tip, ev.clientX, ev.clientY) : hide();
  });
  document.addEventListener("focusin", (ev) => {
    const el = ev.target.closest?.("[data-tip]");
    if (!el) return hide();
    const r = el.getBoundingClientRect();
    show(el.dataset.tip, r.left + r.width / 2, r.top + r.height / 2);
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hide(); });
  addEventListener("scroll", hide, { passive: true });

  // --- Section active dans la barre de sections ------------------------------
  const links = [...document.querySelectorAll(".sections a")];
  if (links.length && "IntersectionObserver" in window) {
    const bar = document.querySelector(".sections");
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (!en.isIntersecting) return;
        links.forEach((a) => {
          const on = a.hash === "#" + en.target.id;
          a.classList.toggle("on", on);
          if (on) bar.scrollTo({ left: a.offsetLeft - bar.clientWidth / 2 + a.clientWidth / 2, behavior: "smooth" });
        });
      });
    }, { rootMargin: "-35% 0px -60% 0px" });
    links.forEach((a) => { const t = document.querySelector(a.hash); if (t) io.observe(t); });
  }

  // --- Courbes (dessinées à la largeur réelle) ------------------------------
  const pctFmt = (v) => Math.round(v * 100) + " %";
  const svgNS = "http://www.w3.org/2000/svg";
  const draw = (box) => {
    const data = JSON.parse(box.dataset.series);
    const w = box.clientWidth, h = box.clientHeight, m = { l: 40, r: 12, t: 12, b: 26 };
    const all = data.series.flatMap((s) => s.valeurs).filter((v) => v != null);
    const top = Math.max(0.1, Math.ceil(Math.max(...all, 0) * 10) / 10);
    const n = data.semaines.length;
    const x = (i) => m.l + (n === 1 ? (w - m.l - m.r) / 2 : i * (w - m.l - m.r) / (n - 1));
    const y = (v) => m.t + (1 - v / top) * (h - m.t - m.b);
    let out = "";
    for (let k = 0; k <= 4; k++) {
      const v = top * k / 4;
      out += `<line class="gl" x1="${m.l}" x2="${w - m.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.l - 6}" y="${y(v) + 4}" text-anchor="end">${pctFmt(v)}</text>`;
    }
    const step = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((w - m.l) / 56))));
    data.semaines.forEach((s, i) => { if (i % step === 0 || i === n - 1) out += `<text x="${x(i)}" y="${h - 6}" text-anchor="middle">${s}</text>`; });
    data.series.forEach((s) => {
      let d = "", pen = false;
      s.valeurs.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? "L" : "M") + x(i) + " " + y(v); pen = true; });
      out += `<g class="s${s.slot}"><path class="ln" d="${d}"/>`;
      s.valeurs.forEach((v, i) => { if (v != null) out += `<circle class="pt" r="4" cx="${x(i)}" cy="${y(v)}"/>`; });
      out += "</g>";
    });
    out += `<line class="cross" y1="${m.t}" y2="${h - m.b}" x1="-10" x2="-10"/>`;
    box.innerHTML = `<svg xmlns="${svgNS}" viewBox="0 0 ${w} ${h}" aria-hidden="true">${out}</svg>`;
    const cross = box.querySelector(".cross");
    box.onpointermove = (ev) => {
      const r = box.getBoundingClientRect();
      const i = Math.max(0, Math.min(n - 1, Math.round((ev.clientX - r.left - m.l) / ((w - m.l - m.r) / Math.max(n - 1, 1)))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i));
      const lines = data.series.filter((s) => s.valeurs[i] != null).sort((a, b) => b.valeurs[i] - a.valeurs[i])
        .map((s) => `${s.nom} : ${pctFmt(s.valeurs[i])}`);
      show(`${data.semaines[i]} · ` + (lines.join(" · ") || "aucune donnée"), ev.clientX, ev.clientY);
    };
    box.onpointerleave = () => { cross.setAttribute("x1", -10); cross.setAttribute("x2", -10); hide(); };
  };
  const charts = document.querySelectorAll(".linechart");
  if (charts.length) {
    const ro = "ResizeObserver" in window ? new ResizeObserver((es) => es.forEach((en) => draw(en.target))) : null;
    charts.forEach((c) => (ro ? ro.observe(c) : draw(c)));
  }

  // --- Explorateur de produits ---------------------------------------------
  const box = document.querySelector(".explorer");
  if (!box) return;
  const rows = JSON.parse(box.querySelector(".product-data").textContent);
  rows.forEach((r) => { r.d = r.p && r.b ? Math.round(100 * (r.b - r.p) / r.b) : null; });
  const form = box.querySelector(".filters");
  const body = box.querySelector("tbody");
  const count = box.querySelector(".count");
  const more = box.querySelector(".more");
  const euro = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const fold = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const step = matchMedia("(max-width: 760px)").matches ? 20 : 60;
  let sort = { key: null, dir: 1 }, limit = step;

  const render = () => {
    const f = new FormData(form);
    const q = fold(f.get("q")), e = f.get("e"), r = f.get("r"), promo = f.get("promo");
    let list = rows.filter((x) => (!e || x.e === e) && (!r || x.r === r) && (!promo || x.d)
      && (!q || fold(x.t + " " + x.m + " " + x.v).includes(q)));
    if (sort.key) {
      list = list.slice().sort((a, b) => {
        const va = a[sort.key], vb = b[sort.key];
        if (va == null || va === "") return 1;
        if (vb == null || vb === "") return -1;
        return (typeof va === "number" ? va - vb : String(va).localeCompare(String(vb), "fr")) * sort.dir;
      });
    }
    count.textContent = `${list.length.toLocaleString("fr-FR")} produit${list.length > 1 ? "s" : ""} sur ${rows.length.toLocaleString("fr-FR")}`;
    body.innerHTML = list.slice(0, limit).map((x) => `<tr>
      <td data-l="Enseigne"><span class="store"><i class="dot s${x.s}"></i>${esc(x.e)}</span></td>
      <td data-l="Produit"><a href="${esc(x.u)}">${esc(x.t)}</a>${x.v && x.v !== x.e ? `<small>Vendu par ${esc(x.v)}</small>` : ""}</td>
      <td data-l="Marque">${esc(x.m) || "–"}</td>
      <td data-l="Rayon ou liste">${esc(x.r || x.l)}</td>
      <td data-l="Prix" class="num">${x.p ? `<span class="${x.d ? "pp" : ""}">${euro.format(x.p)}</span>` : "–"}${x.b ? `<small><s>${euro.format(x.b)}</s></small>` : ""}</td>
      <td data-l="Remise" class="num">${x.d ? "−" + x.d + " %" : "–"}</td>
      <td data-l="Note" class="num">${x.n ? String(x.n).replace(".", ",") + `<small>${x.a ?? 0} avis</small>` : "–"}</td></tr>`).join("");
    more.hidden = list.length <= limit;
  };
  form.addEventListener("input", () => { limit = step; render(); });
  form.addEventListener("submit", (ev) => ev.preventDefault());
  more.addEventListener("click", () => { limit += step * 2; render(); });
  box.querySelectorAll("[data-sort]").forEach((b) => b.addEventListener("click", () => {
    const key = b.dataset.sort;
    sort = { key, dir: sort.key === key ? -sort.dir : (["p", "d", "n"].includes(key) ? -1 : 1) };
    box.querySelectorAll("[data-sort]").forEach((o) => o.removeAttribute("aria-sort"));
    b.setAttribute("aria-sort", sort.dir > 0 ? "ascending" : "descending");
    render();
  }));
  render();
})();
