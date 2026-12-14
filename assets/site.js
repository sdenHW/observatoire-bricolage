(() => {
  const root = document.documentElement;
  const saved = localStorage.getItem("theme");
  if (saved) root.dataset.theme = saved;
  document.querySelector(".theme-toggle")?.addEventListener("click", () => {
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    localStorage.setItem("theme", root.dataset.theme);
  });
  document.querySelectorAll(".print").forEach((b) => b.addEventListener("click", () => print()));

  // Infobulles : survol, focus clavier et toucher.
  const tip = document.querySelector(".tooltip");
  const show = (el, x, y) => {
    tip.textContent = el.dataset.tip;
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.min(innerWidth - r.width - 8, Math.max(8, x + 14)) + "px";
    tip.style.top = (y + r.height + 24 > innerHeight ? y - r.height - 12 : y + 16) + "px";
  };
  const hide = () => { tip.hidden = true; };
  document.addEventListener("pointermove", (ev) => {
    const el = ev.target.closest?.("[data-tip]");
    el ? show(el, ev.clientX, ev.clientY) : hide();
  });
  document.addEventListener("focusin", (ev) => {
    const el = ev.target.closest?.("[data-tip]");
    if (!el) return hide();
    const r = el.getBoundingClientRect();
    show(el, r.left + r.width / 2, r.top + r.height / 2);
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hide(); });
  addEventListener("scroll", hide, { passive: true });

  // Section active dans la navigation secondaire.
  const links = [...document.querySelectorAll(".subnav a")];
  if (links.length && "IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (en.isIntersecting) links.forEach((a) => a.classList.toggle("active", a.hash === "#" + en.target.id));
      });
    }, { rootMargin: "-40% 0px -55% 0px" });
    links.forEach((a) => { const t = document.querySelector(a.hash); if (t) io.observe(t); });
  }

  // Explorateur de produits.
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
  let sort = { key: null, dir: 1 }, limit = 60;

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
      <td><span class="store"><span class="swatch s${x.s}"></span>${esc(x.e)}</span></td>
      <td><a href="${esc(x.u)}">${esc(x.t)}</a>${x.v && x.v !== x.e ? `<small>Vendu par ${esc(x.v)}</small>` : ""}</td>
      <td>${esc(x.m) || "–"}</td>
      <td>${esc(x.r || x.l)}</td>
      <td class="num">${x.p ? euro.format(x.p) : "–"}${x.b ? `<small><s>${euro.format(x.b)}</s></small>` : ""}</td>
      <td class="num">${x.d ? "−" + x.d + " %" : "–"}</td>
      <td class="num">${x.n ? String(x.n).replace(".", ",") + `<small>${x.a} avis</small>` : "–"}</td></tr>`).join("");
    more.hidden = list.length <= limit;
  };
  form.addEventListener("input", () => { limit = 60; render(); });
  form.addEventListener("submit", (ev) => ev.preventDefault());
  more.addEventListener("click", () => { limit += 120; render(); });
  box.querySelectorAll("[data-sort]").forEach((b) => b.addEventListener("click", () => {
    const key = b.dataset.sort;
    sort = { key, dir: sort.key === key ? -sort.dir : (["p", "d", "n"].includes(key) ? -1 : 1) };
    box.querySelectorAll("[data-sort]").forEach((o) => o.removeAttribute("aria-sort"));
    b.setAttribute("aria-sort", sort.dir > 0 ? "ascending" : "descending");
    render();
  }));
  render();
})();
