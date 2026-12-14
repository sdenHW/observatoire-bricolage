"""Construit le site statique (tableau de bord, archives, exports) à partir des rapports JSON."""
import argparse
import csv
from datetime import datetime
from html import escape
import io
import json
from pathlib import Path
import shutil

from analyse import THEMES, analyse, discount, history
from veille import ENSEIGNES, RAYONS, ROOT, VERSION, source_url, week_id

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet",
          "août", "septembre", "octobre", "novembre", "décembre")
SLOTS = {name: index for index, name in enumerate(ENSEIGNES, 1)}
STATES = {"ok": "Collecte complète", "partiel": "Collecte partielle", "indisponible": "Inaccessible"}


# --- Formats -------------------------------------------------------------------

def e(value):
    return escape(str(value), quote=True)


def euros(value, digits=None):
    if value is None:
        return "–"
    if digits is None:
        digits = 0 if value >= 100 or float(value).is_integer() else 2
    text = f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")
    return f"{text} €"


def pct(value, digits=0):
    if value is None:
        return "–"
    return f"{value * 100:.{digits}f}".replace(".", ",") + " %"


def number(value):
    return f"{value:,}".replace(",", " ")


def plural(count, singular, plural_form=None):
    return f"{number(count)} {singular if count == 1 else (plural_form or singular + 's')}"


def short_date(report):
    day = datetime.fromisoformat(report["collecte"])
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def week_label(report):
    year, week = report["semaine"].split("-W")
    return f"Semaine {int(week)} · {year}"


def swatch(name):
    return f'<span class="swatch s{SLOTS[name]}" aria-hidden="true"></span>'


def store(name):
    return f'<span class="store">{swatch(name)}{e(name)}</span>'


# --- Gabarit -------------------------------------------------------------------

NAV = (("synthese", "Synthèse"), ("enseignes", "Enseignes"), ("rayons", "Prix par rayon"),
       ("duels", "Duels de prix"), ("promotions", "Promotions"), ("marques", "Marques"),
       ("ventes", "Meilleures ventes"), ("temps-forts", "Temps forts"), ("evolution", "Évolution"),
       ("produits", "Produits"))


def page(title, content, depth="", current="", subnav=True):
    def link(text, path, key):
        active = ' aria-current="page"' if key == current else ""
        return f'<a href="{depth}{path}"{active}>{text}</a>'
    sections = "".join(f'<a href="#{key}">{label}</a>' for key, label in NAV) if subnav else ""
    sub = f'<nav class="subnav" aria-label="Sections du rapport"><div class="wrap">{sections}</div></nav>' if subnav else ""
    return f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Veille concurrentielle hebdomadaire du bricolage en France : prix, promotions, marques et temps forts.">
  <meta name="theme-color" content="#13201a">
  <title>{e(title)} · Observatoire Bricolage</title>
  <link rel="stylesheet" href="{depth}assets/site.css">
  <script src="{depth}assets/site.js" defer></script>
</head>
<body>
  <a class="skip" href="#contenu">Aller au contenu</a>
  <header class="masthead">
    <div class="wrap header-inner">
      <a class="brand" href="{depth}index.html"><span class="brand-mark" aria-hidden="true"></span>
        <span>Observatoire <strong>Bricolage</strong></span></a>
      <nav aria-label="Navigation principale">
        {link("Dernière veille", "index.html", "home")}
        {link("Archives", "archives/index.html", "archives")}
        {link("Méthodologie", "methodologie.html", "methode")}
        <button class="theme-toggle" type="button" aria-label="Basculer le thème clair ou sombre">◐</button>
      </nav>
    </div>
  </header>
  {sub}
  <main id="contenu">{content}</main>
  <footer class="footer"><div class="wrap footer-inner">
    <span>Observatoire Bricolage · veille publique, sans volume de vente</span>
    <a href="{depth}methodologie.html">Méthodologie et limites</a>
  </div></footer>
  <div class="tooltip" role="status" hidden></div>
</body>
</html>
"""


def section(key, kicker, title, intro, body, extra_class=""):
    intro_html = f'<p class="section-intro">{intro}</p>' if intro else ""
    return f"""<section class="block {extra_class}" id="{key}" aria-labelledby="titre-{key}">
  <header class="block-head"><span class="kicker">{kicker}</span><h2 id="titre-{key}">{title}</h2>{intro_html}</header>
  {body}
</section>"""


def table(headers, rows, caption, numeric=()):
    head = "".join(f'<th scope="col"{" class=num" if i in numeric else ""}>{h}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td{" class=num" if i in numeric else ""}>{cell}</td>' for i, cell in enumerate(row)) + "</tr>"
                   for row in rows)
    return (f'<details class="data-table"><summary>Voir les données ({caption})</summary>'
            f'<div class="table-scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></details>')


def empty(message):
    return f'<p class="empty-note">{message}</p>'


# --- Graphiques SVG --------------------------------------------------------------

def hbars(items, maximum, unit_format, label_width=130, width=560, color_by_store=False, row=30):
    """Barres horizontales : items = [(libellé, valeur, info-bulle)]."""
    if not items:
        return ""
    height = row * len(items) + 8
    plot = width - label_width - 70
    parts = []
    for index, (label, value, tip) in enumerate(items):
        y = index * row + 4
        length = 0 if not maximum else max(2, plot * value / maximum) if value else 0
        cls = f"bar s{SLOTS[label]}" if color_by_store else "bar mono"
        parts.append(
            f'<g class="mark" data-tip="{e(tip)}" tabindex="0">'
            f'<rect class="hit" x="0" y="{y - 2}" width="{width}" height="{row}" />'
            f'<text class="axis-label" x="{label_width - 10}" y="{y + row / 2}" text-anchor="end" dominant-baseline="middle">{e(label)}</text>'
            f'<rect class="track" x="{label_width}" y="{y + row / 2 - 7}" width="{plot}" height="14" rx="4" />'
            f'<rect class="{cls}" x="{label_width}" y="{y + row / 2 - 7}" width="{length:.1f}" height="14" rx="4" />'
            f'<text class="value-label" x="{label_width + length + 8:.1f}" y="{y + row / 2}" dominant-baseline="middle">{e(unit_format(value))}</text>'
            f'</g>')
    return f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Graphique en barres">{"".join(parts)}</svg>'


def range_chart(rayon):
    """Fourchette de prix par enseigne : min–max, quartiles, médiane."""
    series = rayon["series"]
    width, left, right, row = 620, 112, 24, 40
    cap = max(item["q3"] for item in series) * 1.8
    top = max(min(max(item["max"] for item in series), cap), 1)
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if top / s <= 6)
    top = step * -(-top // step)
    plot = width - left - right

    def x(value):
        return left + plot * min(value, top) / top
    height = row * len(series) + 34
    grid = "".join(
        f'<line class="grid" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="0" y2="{height - 22}" />'
        f'<text class="tick" x="{x(v):.1f}" y="{height - 6}" text-anchor="middle">{e(euros(v, 0))}</text>'
        for v in range(0, int(top) + 1, int(step)))
    marks = []
    for index, item in enumerate(series):
        y = index * row + row / 2 + 2
        clipped = item["max"] > top
        tip = (f'{item["enseigne"]} · {rayon["rayon"]} — {item["n"]} produits · médiane {euros(item["mediane"])} · '
               f'50 % entre {euros(item["q1"])} et {euros(item["q3"])} · de {euros(item["min"])} à {euros(item["max"])}')
        marks.append(
            f'<g class="mark" data-tip="{e(tip)}" tabindex="0">'
            f'<rect class="hit" x="0" y="{y - row / 2}" width="{width}" height="{row}" />'
            f'<text class="axis-label" x="{left - 12}" y="{y}" text-anchor="end" dominant-baseline="middle">{e(item["enseigne"])}</text>'
            f'<line class="whisker" x1="{x(item["min"]):.1f}" x2="{x(item["max"]):.1f}" y1="{y}" y2="{y}" />'
            + (f'<path class="clip" d="M{x(top) - 6:.1f},{y - 5} l6,5 l-6,5" />' if clipped else "") +
            f'<rect class="iqr s{SLOTS[item["enseigne"]]}" x="{x(item["q1"]):.1f}" y="{y - 8}" width="{max(x(item["q3"]) - x(item["q1"]), 3):.1f}" height="16" rx="4" />'
            f'<circle class="median" cx="{x(item["mediane"]):.1f}" cy="{y}" r="5" />'
            f'<text class="value-label" x="{x(item["mediane"]):.1f}" y="{y - 13}" text-anchor="middle">{e(euros(item["mediane"], 0))}</text>'
            f'</g>')
    return (f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Fourchettes de prix, {e(rayon["rayon"])}">{grid}{"".join(marks)}</svg>')


def stacked_brands(split, brands):
    width, left, row = 1120, 130, 30
    total_max = max(count for _, count in brands)
    plot = width - left - 50
    stores = [name for name in ENSEIGNES if any(split[brand].get(name) for brand, _ in brands)]
    parts = []
    for index, (brand, count) in enumerate(brands):
        y = index * row + 4
        cursor = left
        parts.append(f'<text class="axis-label" x="{left - 10}" y="{y + row / 2}" text-anchor="end" dominant-baseline="middle">{e(brand)}</text>')
        for name in stores:
            value = split[brand].get(name, 0)
            if not value:
                continue
            length = plot * value / total_max
            parts.append(
                f'<g class="mark" data-tip="{e(f"{brand} · {name} : {plural(value, "produit")}")}" tabindex="0">'
                f'<rect class="bar s{SLOTS[name]}" x="{cursor:.1f}" y="{y + row / 2 - 8}" width="{max(length - 2, 1):.1f}" height="16" rx="3" /></g>')
            cursor += length
        parts.append(f'<text class="value-label" x="{cursor + 6:.1f}" y="{y + row / 2}" dominant-baseline="middle">{count}</text>')
    legend = "".join(f'<li>{swatch(name)}{e(name)}</li>' for name in stores)
    return (f'<ul class="legend">{legend}</ul><svg class="chart" viewBox="0 0 {width} {row * len(brands) + 8}" role="img" '
            f'aria-label="Marques les plus présentes, réparties par enseigne">{"".join(parts)}</svg>')


def histogram(bins):
    width, height, bottom, left = 400, 220, 26, 10
    peak = max((item["n"] for item in bins), default=0) or 1
    band = (width - left) / len(bins)
    parts = []
    for index, item in enumerate(bins):
        h = (height - bottom - 20) * item["n"] / peak
        x = left + index * band + 6
        label = f'{item["de"]}–{min(item["a"], 100)} %' if item["a"] <= 100 else f'≥ {item["de"]} %'
        tip = f'Remise de {label} : {plural(item["n"], "produit")}'
        parts.append(
            f'<g class="mark" data-tip="{e(tip)}" tabindex="0">'
            f'<rect class="hit" x="{x - 6}" y="0" width="{band}" height="{height}" />'
            f'<rect class="bar mono" x="{x:.1f}" y="{height - bottom - h:.1f}" width="{band - 12:.1f}" height="{h:.1f}" rx="3" />'
            f'<text class="value-label" x="{x + (band - 12) / 2:.1f}" y="{height - bottom - h - 6:.1f}" text-anchor="middle">{item["n"]}</text>'
            f'<text class="tick" x="{x + (band - 12) / 2:.1f}" y="{height - 8}" text-anchor="middle">{e(label)}</text></g>')
    return (f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Répartition des remises affichées">'
            f'<line class="baseline" x1="{left}" x2="{width}" y1="{height - bottom}" y2="{height - bottom}" />{"".join(parts)}</svg>')


def heatmap(themes, temps_forts):
    names = [name for name in ENSEIGNES if name in themes]
    if not names:
        return empty("Aucun titre de section relevé sur les pages d'accueil.")
    head = "".join(f'<th scope="col"><span>{e(theme)}</span></th>' for theme in THEMES)
    peak = max((len(v) for name in names for v in themes[name].values()), default=1) or 1
    rows = []
    for name in names:
        cells = []
        for theme in THEMES:
            hits = themes[name][theme]
            level = 0 if not hits else 1 + round(3 * (len(hits) - 1) / max(peak - 1, 1))
            tip = f"{name} · {theme} : " + (" / ".join(hits) if hits else "aucun titre")
            cells.append(f'<td class="heat h{level}" data-tip="{e(tip)}" tabindex="0">{len(hits) or ""}</td>')
        rows.append(f'<tr><th scope="row">{store(name)}</th>{"".join(cells)}</tr>')
    return (f'<div class="table-scroll"><table class="heatmap"><thead><tr><th></th>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            '<p class="chart-note">Nombre de titres de section de la page d\'accueil associés à chaque thème. '
            'Un titre peut relever de plusieurs thèmes.</p>')


def line_chart(points):
    names = [name for name in ENSEIGNES if any(name in point["enseignes"] for point in points)]
    width, height, left, right, top, bottom = 620, 240, 44, 110, 14, 28
    count = len(points)
    peak = max((point["enseignes"][n]["part_promo"] for point in points for n in point["enseignes"]), default=0.1)
    peak = max(0.1, min(1, (int(peak * 10) + 1) / 10))

    def x(i):
        return left + (width - left - right) * (i / (count - 1) if count > 1 else .5)

    def y(v):
        return top + (height - top - bottom) * (1 - v / peak)
    grid = "".join(
        f'<line class="grid" x1="{left}" x2="{width - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" />'
        f'<text class="tick" x="{left - 6}" y="{y(v):.1f}" text-anchor="end" dominant-baseline="middle">{round(v * 100)} %</text>'
        for v in [peak * k / 4 for k in range(5)])
    ticks = "".join(f'<text class="tick" x="{x(i):.1f}" y="{height - 8}" text-anchor="middle">S{int(p["semaine"][-2:])}</text>'
                    for i, p in enumerate(points))
    lines = []
    for name in names:
        coords = [(x(i), y(p["enseignes"][name]["part_promo"]), p) for i, p in enumerate(points) if name in p["enseignes"]]
        path = " ".join(f'{"M" if k == 0 else "L"}{cx:.1f},{cy:.1f}' for k, (cx, cy, _) in enumerate(coords))
        dots = "".join(
            f'<circle class="dot s{SLOTS[name]}" cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" data-tip="{e(f"{name} · S{int(p["semaine"][-2:])} : {pct(p["enseignes"][name]["part_promo"])} en promotion")}" tabindex="0" />'
            for cx, cy, p in coords)
        end = coords[-1]
        lines.append(f'<path class="line s{SLOTS[name]}" d="{path}" />{dots}'
                     f'<text class="value-label" x="{end[0] + 10:.1f}" y="{end[1]:.1f}" dominant-baseline="middle">{e(name)}</text>')
    return (f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Part de produits en promotion par semaine">'
            f'{grid}{ticks}{"".join(lines)}</svg>')


# --- Sections ----------------------------------------------------------------------

def headline(data):
    k = data["kpi"]
    parts = []
    promo = [item for item in data["enseignes"] if item["part_promo"] is not None and item["avec_prix"] >= 10]
    if promo:
        lead = max(promo, key=lambda item: item["part_promo"])
        parts.append(f"<strong>{e(lead['enseigne'])}</strong> affiche la plus forte pression promotionnelle, "
                     f"avec {pct(lead['part_promo'])} de produits à prix barré")
    if data["victoires"]:
        winner, count = data["victoires"].most_common(1)[0]
        parts.append(f"<strong>{e(winner)}</strong> est le moins cher sur {count} des {k['duels']} produits vendus à l'identique")
    gaps = [r for r in data["rayons"] if r["ecart"] is not None]
    if gaps:
        widest = max(gaps, key=lambda r: r["ecart"])
        parts.append(f"l'écart de prix médian le plus large concerne les <strong>{e(widest['rayon'].lower())}</strong> "
                     f"({pct(widest['ecart'])})")
    if not parts:
        return "Les premières observations alimenteront la synthèse."
    text = " ; ".join(parts) + "."
    return text[0].upper() + text[1:] if not text.startswith("<") else text


def synthese(data, report):
    k = data["kpi"]
    tiles = [
        (number(k["produits"]), "produits relevés", f'{number(k["avec_prix"])} avec un prix affiché'),
        (f'{k["enseignes_actives"]}/{k["enseignes_suivies"]}', "enseignes avec données", f'{k["rayons"]} rayons comparés'),
        (pct(k["part_promo"]), "de produits en promotion", f'remise moyenne {pct((k["remise_moyenne"] or 0) / 100)}'),
        (number(k["duels"]), "produits comparables", "même EAN chez plusieurs enseignes"),
        (euros(k["prix_median"]), "prix médian relevé", "tous rayons et sélections"),
        (number(k["marques"]), "marques identifiées", "dans les titres et fiches"),
    ]
    cards = "".join(f'<div class="kpi"><dd>{value}</dd><dt>{label}</dt><span>{e(note)}</span></div>' for value, label, note in tiles)
    return f"""<div class="synthese" id="synthese">
  <p class="lede">{headline(data)}</p>
  <dl class="kpis">{cards}</dl>
</div>"""


def retailer_cards(data):
    cards = []
    for item in data["enseignes"]:
        state = item["etat"]
        label = STATES[state]
        if state == "ok" and not item["produits"]:
            state, label = "partiel", "Lue, sans produit lisible"
        rows = [
            ("Produits relevés", number(item["produits"])),
            ("Prix médian", euros(item["prix_median"])),
            ("En promotion", pct(item["part_promo"])),
            ("Remise moyenne", pct(item["remise_moyenne"] / 100) if item["remise_moyenne"] is not None else "–"),
            ("Note moyenne", f'{item["note_moyenne"]:.1f}'.replace(".", ",") + " / 5" if item["note_moyenne"] else "–"),
            ("Vendeurs tiers", pct(item["part_marketplace"]) if item["part_marketplace"] is not None else "–"),
        ]
        stats = "".join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in rows)
        brands = ", ".join(f"{e(b)} ({n})" for b, n in item["top_marques"]) or "–"
        note = ""
        if item["remarque"]:
            note = f'<p class="card-note">{e(item["remarque"])}</p>'
        elif item["erreurs"] and state != "ok":
            note = f'<p class="card-note">Accès refusé ou bloqué ({e(item["erreurs"][0])}). Collecte retentée chaque semaine.</p>'
        cards.append(f"""<article class="retailer s{SLOTS[item['enseigne']]} state-{state}">
  <header><h3>{swatch(item['enseigne'])}{e(item['enseigne'])}</h3><span class="pill {state}">{label}</span></header>
  <p class="profile">{e(item['profil'])} · {item['pages']}/{item['pages_prevues']} pages lues</p>
  <dl class="mini-stats">{stats}</dl>
  <p class="brands"><span>Marques les plus vues</span> {brands}</p>
  {note}
</article>""")
    return f'<div class="retailers">{"".join(cards)}</div>'


def rayons_section(data):
    if not data["rayons"]:
        return empty("Aucun rayon n'a pu être relevé cette semaine.")
    blocks = []
    for rayon in data["rayons"]:
        gap = f'<span class="badge">Écart des médianes {pct(rayon["ecart"])}</span>' if rayon["ecart"] is not None else ""
        small = [x["enseigne"] for x in rayon["series"] if x["n"] < 15]
        if small:
            gap += f'<span class="badge warn" title="Moins de 15 produits relevés">Échantillon réduit : {e(", ".join(small))}</span>'
        entry = "".join(
            f'<li>{store(s["enseigne"])} <a href="{e(s["entree"]["url"])}">{e(s["entree"]["titre"])}</a> '
            f'<strong>{euros(s["entree"]["prix"])}</strong></li>' for s in rayon["series"])
        rows = [[e(s["enseigne"]), s["n"], euros(s["min"]), euros(s["q1"]), euros(s["mediane"]), euros(s["q3"]),
                 euros(s["max"]), pct(s["part_promo"])] for s in rayon["series"]]
        blocks.append(f"""<article class="panel rayon">
  <header class="panel-head"><h3>{e(rayon['rayon'])}</h3><div class="badges">{gap}</div></header>
  {range_chart(rayon)}
  <div class="entry"><span class="mini-title">Premier prix relevé</span><ul>{entry}</ul></div>
  {table(["Enseigne", "Produits", "Min", "1er quartile", "Médiane", "3e quartile", "Max", "En promo"], rows, "fourchettes", numeric=range(1, 8))}
</article>""")
    key = ('<p class="chart-key"><span class="key-whisker"></span>du moins cher au plus cher '
           '<span class="key-iqr"></span>50 % des produits <span class="key-median"></span>prix médian '
           '<span class="key-clip">›</span>au-delà de l\'échelle</p>')
    return key + f'<div class="grid-2">{"".join(blocks)}</div>'


def duels_section(data):
    duels = data["duels"]
    if not duels:
        return empty("Aucun produit identique (même code EAN) n'a été relevé chez deux enseignes cette semaine.")
    wins = data["victoires"]
    stores_in = [name for name in ENSEIGNES if any(name in d["prix"] for d in duels)]
    bars = hbars([(name, wins.get(name, 0), f"{name} : moins cher sur {wins.get(name, 0)} des {len(duels)} produits comparés")
                  for name in stores_in], len(duels), lambda v: f"{v} / {len(duels)}", color_by_store=True, label_width=96, width=380)
    ties = sum(1 for d in duels if not d["moins_cher"])
    head = "".join(f'<th scope="col" class="num">{e(n)}</th>' for n in stores_in)
    rows = []
    for duel in duels[:30]:
        cells = []
        for name in stores_in:
            offer = duel["offres"].get(name)
            if not offer:
                cells.append('<td class="num muted">–</td>')
                continue
            best = " best" if name in duel["moins_cher"] else ""
            cells.append(f'<td class="num{best}"><a href="{e(offer["url"])}">{euros(offer["prix"])}</a></td>')
        rows.append(f'<tr><td class="product">{e(duel["titre"])}<small>EAN {e(duel["ean"])}</small></td>{"".join(cells)}'
                    f'<td class="num"><span class="gap" style="--w:{min(duel["ecart"], 1) * 100:.0f}%">{pct(duel["ecart"])}</span></td></tr>')
    return f"""<div class="grid-duel">
  <article class="panel"><header class="panel-head"><h3>Qui est le moins cher ?</h3></header>
    {bars}
    <p class="chart-note">Sur {plural(len(duels), "produit")} vendu{"s" if len(duels) > 1 else ""} sous le même code EAN par au moins deux enseignes{f", dont {ties} au même prix" if ties else ""}. Une égalité compte pour chaque enseigne concernée.</p>
  </article>
  <article class="panel wide"><header class="panel-head"><h3>Produits identiques, prix différents</h3><span class="badge">trié par écart</span></header>
    <div class="table-scroll"><table class="duels"><thead><tr><th scope="col">Produit</th>{head}<th scope="col" class="num">Écart</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div>
  </article>
</div>"""


def promotions_section(data):
    stores_in = [item for item in data["enseignes"] if item["part_promo"] is not None and item["avec_prix"]]
    if not stores_in:
        return empty("Aucun prix relevé.")
    share = hbars([(i["enseigne"], i["part_promo"], f'{i["enseigne"]} : {pct(i["part_promo"])} des {i["avec_prix"]} produits avec prix sont à prix barré')
                   for i in stores_in], max(i["part_promo"] for i in stores_in) or 1, pct, color_by_store=True, label_width=96, width=380)
    depth = [i for i in stores_in if i["remise_moyenne"] is not None]
    depth_chart = hbars([(i["enseigne"], i["remise_moyenne"], f'{i["enseigne"]} : remise moyenne {pct(i["remise_moyenne"] / 100)}, jusqu\'à {pct(i["remise_max"] / 100)}')
                         for i in depth], max((i["remise_moyenne"] for i in depth), default=1), lambda v: pct(v / 100), color_by_store=True, label_width=96, width=380)
    top = "".join(
        f'<li><span class="discount">−{round(discount(r))} %</span><div><a href="{e(r["url"])}">{e(r["titre"])}</a>'
        f'<small>{store(r["enseigne"])} · <s>{euros(r["prix_barre"])}</s> {euros(r["prix"])}</small></div></li>'
        for r in data["promos"])
    return f"""<div class="grid-3">
  <article class="panel"><header class="panel-head"><h3>Part de produits à prix barré</h3></header>{share}</article>
  <article class="panel"><header class="panel-head"><h3>Profondeur moyenne des remises</h3></header>{depth_chart or empty("Aucune remise relevée.")}</article>
  <article class="panel"><header class="panel-head"><h3>Distribution des remises</h3></header>{histogram(data["histogramme"])}</article>
</div>
<article class="panel"><header class="panel-head"><h3>Plus fortes remises affichées</h3></header><ol class="promo-list">{top}</ol></article>"""


def brands_section(data):
    if not data["marques"]:
        return empty("Aucune marque identifiée.")
    rows = [[e(b), n, ", ".join(f"{e(s)} {c}" for s, c in data["marques_enseignes"][b].most_common())] for b, n in data["marques"]]
    return (f'<article class="panel">{stacked_brands(data["marques_enseignes"], data["marques"])}'
            f'{table(["Marque", "Produits", "Répartition"], rows, "marques", numeric=(1,))}</article>')


def bestsellers_section(data):
    tops = data["top"]
    if not tops:
        return empty("Aucune liste « meilleures ventes » exploitable cette semaine.")
    columns = []
    for name in ENSEIGNES:
        items = sorted((s for item in tops for s in item["sources"] if s["enseigne"] == name), key=lambda s: s["position"])
        if not items:
            continue
        lis = "".join(f'<li><span class="rank">{i:02}</span><div><a href="{e(s["url"])}">{e(s["titre"])}</a>'
                      f'<small>{e(s["liste"])}{" · " + euros(s["prix"]) if s.get("prix") else ""}</small></div></li>' for i, s in enumerate(items[:10], 1))
        columns.append(f'<article class="panel top-list s{SLOTS[name]}"><header class="panel-head"><h3>{store(name)}</h3>'
                       f'<span class="badge">{plural(len(items), "produit")}</span></header><ol>{lis}</ol></article>')
    shared = [item for item in tops if item["score"] > 1]
    note = (f'<p class="chart-note">{plural(len(shared), "produit")} figure{"nt" if len(shared) > 1 else ""} dans les meilleures ventes de plusieurs enseignes.</p>'
            if shared else '<p class="chart-note">Aucun produit ne figure dans les meilleures ventes de deux enseignes cette semaine. '
            'Les listes sont propres à chaque enseigne et la position est un ordre d\'affichage, pas un volume de vente.</p>')
    return note + f'<div class="grid-3">{"".join(columns)}</div>'


def themes_section(data):
    chips = []
    for name, headings in data["temps_forts"].items():
        items = "".join(f"<li>{e(h)}</li>" for h in headings[:12])
        chips.append(f'<article class="panel"><header class="panel-head"><h3>{store(name)}</h3></header><ul class="chips">{items}</ul></article>')
    return (f'<article class="panel">{heatmap(data["themes"], data["temps_forts"])}</article>'
            f'<div class="grid-3">{"".join(chips)}</div>')


def evolution_section(data, points):
    parts = []
    if len(points) >= 2:
        parts.append(f'<article class="panel"><header class="panel-head"><h3>Part de produits en promotion, semaine après semaine</h3></header>{line_chart(points)}</article>')
    else:
        parts.append('<article class="panel placeholder"><h3>Historique en construction</h3><p>Cette édition est la première au nouveau format. '
                     'Dès la prochaine collecte, cette section comparera les prix produit par produit, '
                     'signalera les hausses, les baisses et les nouvelles entrées dans les meilleures ventes, '
                     'et tracera l\'évolution de la pression promotionnelle de chaque enseigne.</p></article>')
    evo = data["evolution"]
    if evo:
        def moves(items, title):
            if not items:
                return f'<article class="panel"><header class="panel-head"><h3>{title}</h3></header>{empty("Aucune variation.")}</article>'
            lis = "".join(f'<li><span class="move {"up" if m["variation"] > 0 else "down"}">{"+" if m["variation"] > 0 else "−"}{pct(abs(m["variation"]))}</span>'
                          f'<div><a href="{e(m["produit"]["url"])}">{e(m["produit"]["titre"])}</a><small>{store(m["produit"]["enseigne"])} · '
                          f'{euros(m["avant"])} → {euros(m["apres"])}</small></div></li>' for m in items[:8])
            return f'<article class="panel"><header class="panel-head"><h3>{title}</h3></header><ol class="promo-list">{lis}</ol></article>'
        parts.append(f'<p class="chart-note">{plural(evo["comparables"], "produit")} présent{"s" if evo["comparables"] > 1 else ""} '
                     f'la semaine précédente avec un prix comparable.</p>'
                     f'<div class="grid-2">{moves(evo["baisses"], "Plus fortes baisses de prix")}{moves(evo["hausses"], "Plus fortes hausses de prix")}</div>')
    return "".join(parts)


def explorer_section(data, csv_name):
    rayons = "".join(f'<option>{e(r)}</option>' for r in RAYONS)
    stores_opts = "".join(f'<option>{e(n)}</option>' for n in ENSEIGNES if any(r["enseigne"] == n for r in data["lignes"]))
    payload = [{
        "e": r["enseigne"], "s": SLOTS[r["enseigne"]], "t": r["titre"], "m": r.get("marque") or "", "p": r.get("prix"),
        "b": r.get("prix_barre"), "r": r.get("rayon") or "", "l": r["liste"], "n": r.get("note"), "a": r.get("avis"),
        "v": r.get("vendeur") or "", "u": r["url"], "k": r["type"],
    } for r in data["lignes"]]
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<article class="panel explorer">
  <form class="filters" aria-label="Filtrer les produits">
    <label>Recherche<input type="search" name="q" placeholder="Produit, marque…"></label>
    <label>Enseigne<select name="e"><option value="">Toutes</option>{stores_opts}</select></label>
    <label>Rayon<select name="r"><option value="">Tous</option>{rayons}</select></label>
    <label class="check"><input type="checkbox" name="promo"> En promotion</label>
    <a class="button ghost" href="{e(csv_name)}" download>Télécharger le CSV</a>
  </form>
  <p class="count" aria-live="polite"></p>
  <div class="table-scroll"><table class="products">
    <thead><tr>
      <th scope="col"><button type="button" data-sort="e">Enseigne</button></th>
      <th scope="col"><button type="button" data-sort="t">Produit</button></th>
      <th scope="col"><button type="button" data-sort="m">Marque</button></th>
      <th scope="col"><button type="button" data-sort="r">Rayon ou liste</button></th>
      <th scope="col" class="num"><button type="button" data-sort="p">Prix</button></th>
      <th scope="col" class="num"><button type="button" data-sort="d">Remise</button></th>
      <th scope="col" class="num"><button type="button" data-sort="n">Note</button></th>
    </tr></thead><tbody></tbody></table></div>
  <button type="button" class="button ghost more" hidden>Afficher plus</button>
  <script type="application/json" class="product-data">{blob}</script>
</article>"""


def coverage_block(data):
    rows = [[store(i["enseigne"]), e(i["profil"]), STATES[i["etat"]], f'{i["pages"]}/{i["pages_prevues"]}', number(i["produits"]),
             e(i["remarque"] or "; ".join(i["erreurs"]) or "–")] for i in data["enseignes"]]
    head = "".join(f'<th scope="col">{h}</th>' for h in ("Enseigne", "Profil", "État", "Pages", "Produits", "Détail"))
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<div class="table-scroll"><table class="coverage"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def dashboard(report, data, points, csv_name):
    blocks = [
        synthese(data, report),
        section("enseignes", "01 · Panorama", "Les enseignes suivies",
                "Ce que chaque site a montré cette semaine : volume relevé, niveau de prix, promotions et vendeurs tiers.",
                retailer_cards(data)),
        section("rayons", "02 · Positionnement prix", "Fourchettes de prix par rayon",
                "Les mêmes familles de produits relevées chez plusieurs enseignes. La boîte couvre la moitié centrale des prix, le point marque la médiane.",
                rayons_section(data)),
        section("duels", "03 · Comparaison directe", "Duels de prix sur produits identiques",
                "Produits portant le même code EAN chez plusieurs enseignes : la comparaison la plus juste possible.",
                duels_section(data)),
        section("promotions", "04 · Pression promotionnelle", "Promotions et remises",
                "Un produit est en promotion quand un prix barré supérieur au prix de vente est affiché.",
                promotions_section(data)),
        section("marques", "05 · Assortiment", "Les marques les plus visibles",
                "Nombre de produits relevés par marque, toutes listes confondues.", brands_section(data)),
        section("ventes", "06 · Popularité", "Meilleures ventes affichées",
                "Produits présentés dans des blocs explicitement intitulés « Meilleures ventes », « Top ventes » ou équivalent.",
                bestsellers_section(data)),
        section("temps-forts", "07 · Discours commercial", "Temps forts des pages d'accueil",
                "Les titres de section des pages d'accueil, regroupés par thème : ce que chaque enseigne pousse en ce moment.",
                themes_section(data)),
        section("evolution", "08 · Tendances", "Évolution d'une semaine à l'autre", "", evolution_section(data, points)),
        section("produits", "09 · Données", "Explorer tous les produits relevés",
                "Filtrer, trier et télécharger l'ensemble des observations de la semaine.", explorer_section(data, csv_name)),
        section("couverture", "Annexe", "Couverture de la collecte", "", coverage_block(data)),
    ]
    return f'<div class="wrap dashboard">{"".join(blocks)}</div>'


def hero(title, description, label, actions=""):
    return f"""<section class="hero"><div class="wrap hero-inner">
  <div class="eyebrow"><span class="dot"></span>{label}</div>
  <h1>{title}</h1>
  <p>{description}</p>
  <div class="hero-actions">{actions}</div>
</div></section>"""


def methodology_page():
    rayons = "".join(f"<li><strong>{e(r)}</strong> : {', '.join(e(n) for n in paths if n in ENSEIGNES)}</li>" for r, paths in RAYONS.items())
    stores = "".join(f"<li><strong>{e(n)}</strong> ({e(c['domaine'])}) · {e(c['profil'])}</li>" for n, c in ENSEIGNES.items())
    return f"""<div class="wrap prose">
<section class="panel"><h2>Ce qui est relevé</h2>
<p>Chaque lundi à 9 h (heure de Paris), le collecteur lit le HTML public de la page d'accueil de chaque enseigne
et d'un panier de pages rayons. Pour chaque produit affiché, il conserve : titre, marque, code EAN quand il est publié,
prix de vente, prix barré, note et nombre d'avis, vendeur (enseigne ou vendeur tiers), badges commerciaux, liste d'origine et position d'affichage.</p>
<h3>Enseignes suivies</h3><ul>{stores}</ul>
<h3>Rayons comparés</h3><ul>{rayons}</ul>
<p>Leroy Merlin est volontairement exclu du périmètre.</p></section>
<section class="panel"><h2>Comment lire les indicateurs</h2>
<ul>
<li><strong>Prix médian et fourchettes</strong> : calculés sur les produits listés dans une page rayon, dans l'ordre d'affichage par défaut de l'enseigne (première page). Ils décrivent l'offre mise en avant, pas tout le catalogue.</li>
<li><strong>Promotion</strong> : prix barré strictement supérieur au prix de vente. La remise est l'écart rapporté au prix barré.</li>
<li><strong>Duels de prix</strong> : produits portant le même code EAN chez au moins deux enseignes. C'est la seule comparaison de prix à périmètre strictement identique.</li>
<li><strong>Meilleures ventes</strong> : produits présents dans un bloc intitulé « Meilleures ventes », « Top ventes » ou équivalent. La position est un ordre d'affichage, aucun volume de vente n'est connu.</li>
<li><strong>Temps forts</strong> : titres de section de la page d'accueil, classés par mots-clés dans huit thèmes.</li>
<li><strong>Vendeurs tiers</strong> : part des produits affichés vendus par un autre vendeur que l'enseigne (marketplace).</li>
</ul></section>
<section class="panel"><h2>Règles de collecte</h2>
<ul>
<li>Seul le HTML public est lu, sans connexion ni compte ni API privée. Le robot s'identifie (<code>ObservatoireBricolage</code>), respecte <code>robots.txt</code> et espace ses requêtes d'au moins 1,5 seconde.</li>
<li>Un site qui répond par une protection anti-robot (Cloudflare, captcha, refus HTTP 403) est noté « inaccessible » : la collecte ne cherche pas à contourner ces protections et retente la semaine suivante.</li>
<li>Les prix peuvent dépendre du magasin choisi, de la région ou d'une carte de fidélité : seuls les prix affichés par défaut à un visiteur anonyme sont relevés.</li>
</ul></section>
</div>"""


# --- Chargement et construction ------------------------------------------------------

def load_reports(directory):
    reports = []
    for path in sorted(directory.glob("*.json"), reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("version") != VERSION:
            raise ValueError(f"Format de rapport inattendu dans {path.name}.")
        if report["semaine"] != path.stem or week_id(datetime.fromisoformat(report["collecte"])) != path.stem:
            raise ValueError(f"Semaine incohérente dans {path.name}.")
        if any(name not in ENSEIGNES for name in report["couverture"]):
            raise ValueError(f"Enseigne inconnue dans {path.name}.")
        for row in report["produits"]:
            domain = ENSEIGNES.get(row.get("enseigne"), {}).get("domaine")
            if (not domain or not row.get("titre") or not source_url(row.get("url"), domain)
                    or row.get("type") not in {"top", "rayon", "accueil"}
                    or (row.get("prix") is not None and not 0 < row["prix"] < 100_000)):
                raise ValueError(f"Produit invalide dans {path.name} : {row.get('titre')!r}.")
        reports.append(report)
    return reports


def export_csv(rows):
    buffer = io.StringIO()
    fields = ("enseigne", "type", "liste", "rayon", "position", "titre", "marque", "ean", "prix", "prix_barre",
              "remise_pct", "note", "avis", "vendeur", "badges", "url")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(fields)
    for row in rows:
        values = dict(row, remise_pct=discount(row), badges=" | ".join(row.get("badges") or []))
        writer.writerow(["" if values.get(f) is None else values.get(f) for f in fields])
    return "﻿" + buffer.getvalue()


def build(directory, output):
    reports = load_reports(directory)
    latest = next(iter(reports), None)
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    shutil.copytree(ROOT / "assets", output / "assets")

    def write(path, content):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    by_week = sorted(reports, key=lambda r: r["semaine"])
    points = history(reports)
    analyses = {}
    for index, report in enumerate(by_week):
        previous = by_week[index - 1] if index else None
        analyses[report["semaine"]] = analyse(report, previous)

    for report in reports:
        week = report["semaine"]
        data = analyses[week]
        base = f"rapports/{week}"
        write(f"{base}/produits.csv", export_csv(data["lignes"]))
        upto = [p for p in points if p["semaine"] <= week]
        actions = (f'<a class="button" href="produits.csv" download>Télécharger les données</a>'
                   f'<button class="button ghost print" type="button">Imprimer / PDF</button>')
        write(f"{base}/index.html", page(week_label(report), hero(
            f"Veille bricolage · {week_label(report)}",
            f"Relevé du {short_date(report)} : prix, promotions, marques et temps forts de {plural(data['kpi']['enseignes_suivies'], 'enseigne')}.",
            "Rapport hebdomadaire", actions) + dashboard(report, data, upto, "produits.csv"), "../../", "archives"))

    if latest:
        data = analyses[latest["semaine"]]
        actions = (f'<a class="button" href="rapports/{latest["semaine"]}/produits.csv" download>Télécharger les données</a>'
                   f'<a class="button ghost" href="archives/index.html">Toutes les semaines</a>')
        content = hero("La veille concurrentielle du bricolage",
                       f"Relevé du {short_date(latest)} · {plural(data['kpi']['produits'], 'produit')} observés chez "
                       f"{plural(data['kpi']['enseignes_actives'], 'enseigne')}, comparés rayon par rayon et code EAN par code EAN.",
                       week_label(latest), actions) + dashboard(latest, data, points, f'rapports/{latest["semaine"]}/produits.csv')
    else:
        content = hero("La veille concurrentielle du bricolage", "La première collecte alimentera ce tableau de bord.",
                       "Veille concurrentielle") + '<div class="wrap"><p class="empty-note">Aucun rapport publié.</p></div>'
    write("index.html", page("La veille bricolage", content, current="home", subnav=bool(latest)))

    history_rows = "".join(
        f'<li><a href="../rapports/{r["semaine"]}/index.html"><strong>{week_label(r)}</strong>'
        f'<span>{short_date(r)}</span><span>{plural(analyses[r["semaine"]]["kpi"]["produits"], "produit")}</span>'
        f'<span>{pct(analyses[r["semaine"]]["kpi"]["part_promo"])} en promo</span><span aria-hidden="true">→</span></a></li>'
        for r in reports)
    archives = f'<ul class="history">{history_rows}</ul>' if history_rows else empty("Aucun rapport publié.")
    write("archives/index.html", page("Archives", hero("Archives", "Chaque édition hebdomadaire, avec ses données téléchargeables.",
                                                       "Historique") + f'<div class="wrap"><section class="panel">{archives}</section></div>',
                                      "../", "archives", subnav=False))
    write("methodologie.html", page("Méthodologie", hero("Méthodologie", "Ce que mesure l'observatoire, comment, et ses limites.",
                                                         "Sources et calculs") + methodology_page(), "", "methode", subnav=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    parser.add_argument("--sortie", type=Path, default=ROOT / "_site")
    args = parser.parse_args()
    build(args.rapports, args.sortie)
