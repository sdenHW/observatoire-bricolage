"""Construit le site statique et la PWA (tableau de bord, archives, exports) à partir des rapports JSON."""
import argparse
import csv
from datetime import date, datetime, timedelta
import hashlib
from html import escape
import io
import json
from pathlib import Path
import shutil

from analyse import THEMES, analyse, discount, history
from icones import write_icons
from pictos import icon
from veille import ENSEIGNES, RAYONS, ROOT, VERSION, source_url, week_id

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet",
          "août", "septembre", "octobre", "novembre", "décembre")
SLOTS = {name: index for index, name in enumerate(ENSEIGNES, 1)}
STATES = {"ok": "Collecte complète", "partiel": "Collecte partielle", "indisponible": "Inaccessible"}
PRECACHE_WEEKS = 8
APP = "Observatoire Bricolage"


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


def week_num(week):
    return int(week.split("-W")[1])


SHORT_MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


def week_days(week):
    year, num = week.split("-W")
    monday = date.fromisocalendar(int(year), int(num), 1)
    return monday, monday + timedelta(days=6)


def day_text(day):
    return "1er" if day.day == 1 else str(day.day)


def week_range(week):
    """« du 14 au 20 décembre 2026 », « du 30 novembre au 6 décembre 2026 »…"""
    start, end = week_days(week)
    if start.year != end.year:
        return f"du {day_text(start)} {MONTHS[start.month - 1]} {start.year} au {day_text(end)} {MONTHS[end.month - 1]} {end.year}"
    if start.month != end.month:
        return f"du {day_text(start)} {MONTHS[start.month - 1]} au {day_text(end)} {MONTHS[end.month - 1]} {end.year}"
    return f"du {day_text(start)} au {day_text(end)} {MONTHS[end.month - 1]} {end.year}"


def week_short(week):
    """« 14–20 déc. », « 30 nov.–6 déc. »."""
    start, end = week_days(week)
    if start.month != end.month:
        return f"{start.day} {SHORT_MONTHS[start.month - 1]}–{end.day} {SHORT_MONTHS[end.month - 1]}"
    return f"{start.day}–{end.day} {SHORT_MONTHS[end.month - 1]}"


def week_label(report):
    week = report["semaine"]
    return f"Semaine {week_num(week)} · {week_short(week)} {week_days(week)[1].year}"


def dot(name):
    return f'<i class="dot s{SLOTS[name]}" aria-hidden="true"></i>'


def store(name):
    return f'<span class="store">{dot(name)}{e(name)}</span>'


def cap(text):
    return text[:1].upper() + text[1:]


# --- Gabarit -------------------------------------------------------------------

NAV = (("enseignes", "Enseignes"), ("rayons", "Prix par rayon"), ("duels", "Duels de prix"),
       ("promotions", "Promotions"), ("marques", "Marques"), ("ventes", "Meilleures ventes"),
       ("temps-forts", "Temps forts"), ("evolution", "Évolution"), ("produits", "Produits"))


def page(title, content, depth="", current="", sections=False, weeks=None, week=None):
    def link(text, path, key):
        active = ' aria-current="page"' if key == current else ""
        return f'<a href="{depth}{path}"{active}>{icon(key if key != "home" else "rapport")}<span>{text}</span></a>'
    picker = ""
    if weeks:
        options = "".join(
            f'<option value="{depth}rapports/{w}/index.html"{" selected" if w == week else ""}>Sem. {week_num(w)} · {week_short(w)} {week_days(w)[1].year}</option>'
            for w in weeks)
        picker = f'<label class="picker" for="semaine"><span class="sr">Choisir une semaine</span><select id="semaine">{options}</select></label>'
    sub = ""
    if sections:
        links = "".join(f'<a href="#{key}">{icon(key, "ic sm")}{label}</a>' for key, label in NAV)
        sub = f'<nav class="sections scroll" aria-label="Sections du rapport">{links}</nav>'
    return f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>{e(title)} · {APP}</title>
  <meta name="description" content="Veille concurrentielle hebdomadaire du bricolage en France : prix, promotions, marques et temps forts des enseignes.">
  <meta name="theme-color" content="#ffffff">
  <script>try{{if(localStorage.getItem("theme")==="dark"){{document.documentElement.dataset.theme="dark";document.querySelector('meta[name="theme-color"]').content="#1a2616"}}}}catch(e){{}}</script>
  <link rel="manifest" href="{depth}manifest.webmanifest">
  <link rel="icon" href="{depth}icones/icone-192.png" sizes="192x192">
  <link rel="apple-touch-icon" href="{depth}icones/apple-touch-icon.png">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-title" content="Observatoire">
  <link rel="stylesheet" href="{depth}assets/site.css">
  <script src="{depth}assets/site.js" defer data-root="{depth}"></script>
</head>
<body>
  <a class="skip" href="#contenu">Aller au contenu</a>
  <header class="top">
    <a class="brand" href="{depth}index.html"><span class="mark" aria-hidden="true"></span><span><span class="long">Observatoire </span><b>Bricolage</b></span></a>
    <nav class="main" aria-label="Navigation principale">
      {link("Rapport", "index.html", "home")}
      {link("Archives", "archives/index.html", "archives")}
      {link("Méthode", "methodologie.html", "methode")}
    </nav>
    {picker}
    <button class="install" type="button" hidden>{icon("installer")}<span>Installer l'app</span></button>
  </header>
  {sub}
  <main id="contenu">{content}</main>
  <footer class="foot band">
    <span>{APP} · veille des pages publiques, sans volume de vente</span>
    <span class="offline-state" aria-live="polite" data-icon='{icon("horsligne", "ic sm")}'></span>
    <a href="{depth}methodologie.html">Méthodologie et limites</a>
    <button class="theme-toggle" type="button" aria-pressed="false">{icon("lune", "ic moon")}{icon("soleil", "ic sun")}<span>Mode sombre</span></button>
  </footer>
  <div class="tip" role="status" hidden></div>
</body>
</html>
"""


ICON_SECTIONS = {key for key, _ in NAV} | {"couverture"}


def section(key, title, intro, body, tone=""):
    intro_html = f'<p class="lead">{intro}</p>' if intro else ""
    return f"""<section class="band {tone}" id="{key}" aria-labelledby="t-{key}">
  <div class="inner"><header class="head">{f'<span class="hico">{icon(key)}</span>' if key in ICON_SECTIONS else ""}<div><h2 id="t-{key}">{title}</h2>{intro_html}</div></header>{body}</div>
</section>"""


def table(headers, rows, caption, numeric=()):
    head = "".join(f'<th scope="col"{" class=num" if i in numeric else ""}>{h}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(
        f'<td data-l="{e(headers[i])}"{" class=num" if i in numeric else ""}>{cell}</td>' for i, cell in enumerate(row)) + "</tr>"
        for row in rows)
    return (f'<details class="data"><summary>Voir les données ({caption})</summary>'
            f'<div class="scroll"><table class="stack"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></details>')


def empty(message):
    return f'<p class="empty">{message}</p>'


# --- Graphiques en HTML (proportions en %) ------------------------------------------

def bars(items, maximum, fmt, by_store=True):
    """Barres horizontales : items = [(libellé, valeur, info-bulle)]."""
    rows = []
    for label, value, tip in items:
        width = 0 if not maximum or not value else max(1.5, 100 * value / maximum)
        color = f"s{SLOTS[label]}" if by_store and label in SLOTS else "mono"
        rows.append(f'<div class="bar" data-tip="{e(tip)}" tabindex="0"><span class="lbl">{e(label)}</span>'
                    f'<span class="track"><i class="{color}" style="width:{width:.1f}%"></i></span>'
                    f'<span class="val">{e(fmt(value))}</span></div>')
    return f'<div class="bars">{"".join(rows)}</div>'


def nice_top(value):
    step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if value / s <= 5)
    return step * -(-value // step), step


def range_chart(rayon):
    series = rayon["series"]
    cap_value = max(item["q3"] for item in series) * 1.8
    top, step = nice_top(max(min(max(item["max"] for item in series), cap_value), 1))

    def x(value):
        return 100 * min(value, top) / top
    rows = []
    for item in series:
        clipped = ' <b class="more" aria-hidden="true">›</b>' if item["max"] > top else ""
        tip = (f'{item["enseigne"]} · {rayon["rayon"]} : {plural(item["n"], "produit")}, médiane {euros(item["mediane"])}, '
               f'la moitié entre {euros(item["q1"])} et {euros(item["q3"])}, de {euros(item["min"])} à {euros(item["max"])}')
        rows.append(
            f'<div class="rrow" data-tip="{e(tip)}" tabindex="0"><span class="lbl">{e(item["enseigne"])}</span><span class="rtrack">'
            f'<i class="wh" style="left:{x(item["min"]):.1f}%;width:{x(item["max"]) - x(item["min"]):.1f}%"></i>{clipped}'
            f'<i class="iq s{SLOTS[item["enseigne"]]}" style="left:{x(item["q1"]):.1f}%;width:{max(x(item["q3"]) - x(item["q1"]), 1):.1f}%"></i>'
            f'<i class="md" style="left:{x(item["mediane"]):.1f}%"></i>'
            f'<b class="mv" style="left:{x(item["mediane"]):.1f}%">{e(euros(item["mediane"], 0))}</b></span></div>')
    ticks = "".join(f'<span style="left:{x(v):.1f}%">{e(euros(v, 0))}</span>' for v in range(0, int(top) + 1, int(step)))
    return f'<div class="ranges">{"".join(rows)}<div class="axis"><span class="lbl"></span><span class="ticks">{ticks}</span></div></div>'


def median_picture(data):
    """Le visuel d'ouverture : prix médian par rayon et par enseigne."""
    rows = []
    for rayon in data["rayons"]:
        peak = max(s["mediane"] for s in rayon["series"])
        low = min(s["mediane"] for s in rayon["series"])
        lines = "".join(
            f'<div class="pm" data-tip="{e(f"{s["enseigne"]} · {rayon["rayon"]} : médiane {euros(s["mediane"])} sur {plural(s["n"], "produit")}")}" tabindex="0">'
            f'<span class="who">{e(s["enseigne"])}</span><span class="track"><i class="s{SLOTS[s["enseigne"]]}" style="width:{100 * s["mediane"] / peak:.1f}%"></i></span>'
            f'<span class="val{" win" if s["mediane"] == low and len(rayon["series"]) > 1 else ""}">{e(euros(s["mediane"], 0))}</span></div>'
            for s in rayon["series"])
        rows.append(f'<div class="pr"><h3>{e(rayon["rayon"])}</h3>{lines}</div>')
    if not rows:
        return ""
    return f'<figure class="picture"><figcaption>Prix médian par rayon</figcaption>{"".join(rows)}<p class="note">En vert : le plus bas du rayon.</p></figure>'


def stacked_brands(split, brands):
    peak = max(count for _, count in brands)
    stores = [name for name in ENSEIGNES if any(split[brand].get(name) for brand, _ in brands)]
    rows = []
    for brand, count in brands:
        segs = "".join(
            f'<i class="s{SLOTS[name]}" style="width:{100 * split[brand][name] / peak:.2f}%" '
            f'data-tip="{e(f"{brand} · {name} : {plural(split[brand][name], "produit")}")}"></i>'
            for name in stores if split[brand].get(name))
        rows.append(f'<div class="bar"><span class="lbl">{e(brand)}</span><span class="track seg">{segs}</span><span class="val">{count}</span></div>')
    legend = "".join(f'<li>{dot(name)}{e(name)}</li>' for name in stores)
    return f'<ul class="legend">{legend}</ul><div class="bars">{"".join(rows)}</div>'


def histogram(bins):
    peak = max((item["n"] for item in bins), default=0) or 1
    cols = []
    for item in bins:
        label = f'{item["de"]}–{item["a"]} %' if item["a"] <= 100 else f'{item["de"]} % et +'
        cols.append(f'<div class="col" data-tip="{e(f"Remise de {label} : {plural(item["n"], "produit")}")}" tabindex="0">'
                    f'<b>{item["n"]}</b><span class="cbar"><i style="height:{100 * item["n"] / peak:.1f}%"></i></span><small>{e(label)}</small></div>')
    return f'<div class="hist">{"".join(cols)}</div>'


def heatmap(themes):
    names = [name for name in ENSEIGNES if name in themes]
    if not names:
        return empty("Aucun titre de section relevé sur les pages d'accueil.")
    head = "".join(f'<th scope="col">{e(theme)}</th>' for theme in THEMES)
    peak = max((len(v) for name in names for v in themes[name].values()), default=1) or 1
    rows = []
    for name in names:
        cells = []
        for theme in THEMES:
            hits = themes[name][theme]
            level = 0 if not hits else 1 + round(3 * (len(hits) - 1) / max(peak - 1, 1))
            tip = f"{name} · {theme} : " + (" / ".join(hits) if hits else "aucun titre")
            cells.append(f'<td class="h{level}" data-tip="{e(tip)}" tabindex="0">{len(hits) or ""}</td>')
        rows.append(f'<tr><th scope="row">{store(name)}</th>{"".join(cells)}</tr>')
    return (f'<div class="scroll"><table class="heat"><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            '<p class="note">Nombre de titres de section de la page d\'accueil rattachés à chaque thème.</p>')


def line_chart(points):
    names = [name for name in ENSEIGNES if any(name in p["enseignes"] for p in points)]
    payload = {"semaines": [f'S{week_num(p["semaine"])}' for p in points],
               "series": [{"nom": n, "slot": SLOTS[n], "valeurs": [p["enseignes"].get(n, {}).get("part_promo") for p in points]}
                          for n in names]}
    legend = "".join(f'<li>{dot(n)}{e(n)}</li>' for n in names)
    return (f'<ul class="legend">{legend}</ul><div class="linechart" role="img" aria-label="Part de produits en promotion par semaine et par enseigne" '
            f'data-series="{e(json.dumps(payload))}"></div>')


# --- Titres-constats -------------------------------------------------------------

def rayon_finding(data):
    gaps = [r for r in data["rayons"] if len(r["series"]) > 1]
    if not gaps:
        return None
    wins = {}
    for rayon in gaps:
        cheapest = min(rayon["series"], key=lambda s: s["mediane"])["enseigne"]
        wins[cheapest] = wins.get(cheapest, 0) + 1
    leader, count = max(wins.items(), key=lambda kv: kv[1])
    if len(gaps) == 1:
        return f"{leader} affiche le prix médian le plus bas du seul rayon comparé"
    if count == len(gaps):
        return f"{leader} affiche le prix médian le plus bas sur les {len(gaps)} rayons comparés"
    return f"{leader} affiche le prix médian le plus bas sur {count} des {len(gaps)} rayons comparés"


def promo_leader(data):
    promo = [i for i in data["enseignes"] if i["part_promo"] is not None and i["avec_prix"] >= 10]
    return max(promo, key=lambda i: i["part_promo"]) if promo else None


def duel_finding(data):
    duels, wins = data["duels"], data["victoires"]
    if not duels:
        return "Aucun produit identique relevé chez deux enseignes"
    ties = sum(1 for d in duels if not d["moins_cher"])
    if ties * 2 >= len(duels):
        return f"Même produit, même prix : {ties} des {len(duels)} produits identiques sont au même tarif"
    winner, count = wins.most_common(1)[0]
    if len(duels) == 1:
        return f"{winner} est le moins cher sur le seul produit identique relevé"
    if count == len(duels):
        return f"{winner} est le moins cher sur les {len(duels)} produits identiques"
    return f"{winner} est le moins cher sur {count} des {len(duels)} produits identiques"


def theme_finding(data):
    scores = {theme: sum(1 for name in data["themes"] if data["themes"][name][theme]) for theme in THEMES}
    if not any(scores.values()):
        return "Temps forts des pages d'accueil"
    theme = max(scores, key=scores.get)
    return f"« {theme} » revient chez {scores[theme]} des {len(data['themes'])} enseignes lues"


def headline(data):
    return rayon_finding(data) or "La veille concurrentielle du bricolage"


def summary(data):
    parts = []
    lead = promo_leader(data)
    if lead:
        parts.append(f"{lead['enseigne']} a la plus forte part de produits en promotion ({pct(lead['part_promo'])})")
    if data["duels"]:
        finding = duel_finding(data)
        parts.append(finding[0].lower() + finding[1:])
    return cap(" ; ".join(parts) + ".") if parts else ""


# --- Sections ------------------------------------------------------------------------

def hero(report, data, csv_name):
    k = data["kpi"]
    figures = [
        (number(k["produits"]), "produits relevés", "panier"),
        (f'{k["enseignes_actives"]}/{k["enseignes_suivies"]}', "enseignes avec données", "enseignes"),
        (pct(k["part_promo"]), "en promotion", "promotions"),
        (number(k["duels"]), "produits comparables par EAN", "ean"),
    ]
    figs = "".join(f'<div>{icon(name, "ic fig")}<dt>{label}</dt><dd>{value}</dd></div>' for value, label, name in figures)
    return f"""<section class="hero band" aria-labelledby="t-hero">
  <div class="inner hero-grid">
    <div class="hero-text">
      <p class="when"><span>{icon("calendrier", "ic sm")}Semaine {week_num(report["semaine"])}</span> {e(week_range(report["semaine"]))}</p>
      <p class="stamp">{icon("horloge", "ic sm")}Relevé le {e(short_date(report))}</p>
      <h1 id="t-hero">{e(headline(data))}</h1>
      <p class="sum">{e(summary(data))}</p>
      <dl class="figs">{figs}</dl>
      <div class="actions"><a class="btn" href="#produits">Explorer les produits{icon("suite")}</a><a class="btn ghost" href="{e(csv_name)}" download>{icon("telecharger")}Télécharger le CSV</a></div>
    </div>
    {median_picture(data)}
  </div>
</section>"""


def retailer_cards(data):
    cards = []
    for item in data["enseignes"]:
        state, label = item["etat"], STATES[item["etat"]]
        if state == "ok" and not item["produits"]:
            state, label = "partiel", "Lue, sans produit lisible"
        stats = [("Produits", number(item["produits"])), ("Prix médian", euros(item["prix_median"])),
                 ("En promo", pct(item["part_promo"])),
                 ("Remise moy.", pct(item["remise_moyenne"] / 100) if item["remise_moyenne"] is not None else "–"),
                 ("Note", f'{item["note_moyenne"]:.1f}'.replace(".", ",") + "/5" if item["note_moyenne"] else "–"),
                 ("Vendeurs tiers", pct(item["part_marketplace"]))]
        dl = "".join(f'<div><dt>{a}</dt><dd>{b}</dd></div>' for a, b in stats)
        brands = ", ".join(f"{e(b)} ({n})" for b, n in item["top_marques"]) or "–"
        note = ""
        if item["remarque"]:
            note = f'<p class="cnote">{e(item["remarque"])}</p>'
        elif item["erreurs"] and state != "ok":
            note = f'<p class="cnote">Accès refusé ({e(item["erreurs"][0])}). Nouvelle tentative la semaine prochaine.</p>'
        cards.append(f"""<article class="card store-card {state}">
  <header><h3>{dot(item['enseigne'])}{e(item['enseigne'])}</h3><span class="pill {state}">{icon({"ok": "ok", "partiel": "alerte"}.get(state, "bloque"), "ic sm")}{label}</span></header>
  <p class="meta">{e(item['profil'])} · {item['pages']}/{item['pages_prevues']} pages lues</p>
  <dl class="stats">{dl}</dl>
  <p class="meta"><b>Marques les plus vues :</b> {brands}</p>{note}
</article>""")
    return f'<div class="cards">{"".join(cards)}</div>'


def rayons_section(data):
    if not data["rayons"]:
        return empty("Aucun rayon n'a pu être relevé cette semaine.")
    blocks = []
    for rayon in data["rayons"]:
        badges = f'<span class="tag">Écart des médianes {pct(rayon["ecart"])}</span>' if rayon["ecart"] is not None else ""
        small = [x["enseigne"] for x in rayon["series"] if x["n"] < 15]
        if small:
            badges += f'<span class="tag warn">Échantillon réduit : {e(", ".join(small))}</span>'
        entry = "".join(f'<li>{store(s["enseigne"])}<a href="{e(s["entree"]["url"])}">{e(s["entree"]["titre"])}</a>'
                        f'<b>{euros(s["entree"]["prix"])}</b></li>' for s in rayon["series"])
        rows = [[e(s["enseigne"]), s["n"], euros(s["min"]), euros(s["q1"]), euros(s["mediane"]), euros(s["q3"]),
                 euros(s["max"]), pct(s["part_promo"])] for s in rayon["series"]]
        blocks.append(f"""<article class="card">
  <header class="chead"><h3>{e(rayon['rayon'])}</h3><div class="tags">{badges}</div></header>
  {range_chart(rayon)}
  <p class="sub">Premier prix relevé</p><ul class="entry">{entry}</ul>
  {table(["Enseigne", "Produits", "Min", "1er quartile", "Médiane", "3e quartile", "Max", "En promo"], rows, "fourchettes", numeric=range(1, 8))}
</article>""")
    key = ('<p class="key"><span><i class="k-wh"></i>du moins cher au plus cher</span><span><i class="k-iq"></i>la moitié des produits</span>'
           '<span><i class="k-md"></i>prix médian</span><span><b>›</b>au-delà de l\'échelle</span></p>')
    return key + f'<div class="grid two">{"".join(blocks)}</div>'


def duels_section(data):
    duels = data["duels"]
    if not duels:
        return empty("Aucun produit identique (même code EAN) n'a été relevé chez deux enseignes cette semaine.")
    wins = data["victoires"]
    stores_in = [name for name in ENSEIGNES if any(name in d["prix"] for d in duels)]
    ties = sum(1 for d in duels if not d["moins_cher"])
    chart = bars([(n, wins.get(n, 0), f"{n} : moins cher sur {wins.get(n, 0)} des {plural(len(duels), 'produit')}") for n in stores_in],
                 len(duels), lambda v: f"{v} sur {len(duels)}")
    head = "".join(f'<th scope="col" class="num">{e(n)}</th>' for n in stores_in)
    rows = []
    for duel in duels[:30]:
        cells = []
        for name in stores_in:
            offer = duel["offres"].get(name)
            if not offer:
                cells.append(f'<td class="num muted" data-l="{e(name)}"></td>')
                continue
            best = " best" if name in duel["moins_cher"] else ""
            cells.append(f'<td class="num{best}" data-l="{e(name)}"><a href="{e(offer["url"])}">{euros(offer["prix"])}</a></td>')
        rows.append(f'<tr><td class="prod" data-l="Produit">{e(duel["titre"])}<small>EAN {e(duel["ean"])}</small></td>{"".join(cells)}'
                    f'<td class="num" data-l="Écart"><span class="gap" style="--w:{min(duel["ecart"], 1) * 100:.0f}%">{pct(duel["ecart"])}</span></td></tr>')
    return f"""<div class="grid duel">
  <article class="card"><h3>Qui est le moins cher ?</h3>{chart}
    <p class="note">Sur {plural(len(duels), "produit")} au même code EAN{f", dont {ties} au même prix" if ties else ""}. Une égalité compte pour chaque enseigne concernée.</p></article>
  <article class="card"><h3>Produits identiques, prix différents</h3>
    <div class="scroll"><table class="stack duels"><thead><tr><th scope="col">Produit</th>{head}<th scope="col" class="num">Écart</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div></article>
</div>"""


def promotions_section(data):
    stores_in = [i for i in data["enseignes"] if i["part_promo"] is not None and i["avec_prix"]]
    if not stores_in:
        return empty("Aucun prix relevé.")
    share = bars([(i["enseigne"], i["part_promo"], f'{i["enseigne"]} : {pct(i["part_promo"])} sur {plural(i["avec_prix"], "produit")} avec prix')
                  for i in stores_in], max(i["part_promo"] for i in stores_in) or 1, pct)
    depth = [i for i in stores_in if i["remise_moyenne"] is not None]
    depth_chart = bars([(i["enseigne"], i["remise_moyenne"], f'{i["enseigne"]} : remise moyenne {pct(i["remise_moyenne"] / 100)}, jusqu\'à {pct(i["remise_max"] / 100)}')
                        for i in depth], max((i["remise_moyenne"] for i in depth), default=1), lambda v: pct(v / 100)) if depth else empty("Aucune remise.")
    top = "".join(f'<li><span class="off">−{round(discount(r))} %</span><div><a href="{e(r["url"])}">{e(r["titre"])}</a>'
                  f'<small>{store(r["enseigne"])} · <s>{euros(r["prix_barre"])}</s> <b>{euros(r["prix"])}</b></small></div></li>'
                  for r in data["promos"])
    return f"""<div class="grid three">
  <article class="card"><h3>Part de produits à prix barré</h3>{share}</article>
  <article class="card"><h3>Remise moyenne</h3>{depth_chart}</article>
  <article class="card"><h3>Répartition des remises</h3>{histogram(data["histogramme"])}</article>
</div>
<article class="card"><h3>Plus fortes remises affichées</h3><ol class="list two-col">{top}</ol></article>"""


def brands_section(data):
    if not data["marques"]:
        return empty("Aucune marque identifiée.")
    rows = [[e(b), n, ", ".join(f"{e(s)} {c}" for s, c in data["marques_enseignes"][b].most_common())] for b, n in data["marques"]]
    return f'<article class="card">{stacked_brands(data["marques_enseignes"], data["marques"])}{table(["Marque", "Produits", "Répartition"], rows, "marques", numeric=(1,))}</article>'


def bestsellers_section(data):
    tops = data["top"]
    if not tops:
        return empty("Aucune liste « meilleures ventes » exploitable cette semaine.")
    columns = []
    for name in ENSEIGNES:
        items = sorted((s for item in tops for s in item["sources"] if s["enseigne"] == name), key=lambda s: s["position"])
        if not items:
            continue
        lis = "".join(f'<li><span class="rank">{i}</span><div><a href="{e(s["url"])}">{e(s["titre"])}</a>'
                      f'<small>{e(s["liste"])}{" · " + euros(s["prix"]) if s.get("prix") else ""}</small></div></li>'
                      for i, s in enumerate(items[:10], 1))
        columns.append(f'<article class="card"><header class="chead"><h3>{store(name)}</h3><span class="tag">{plural(len(items), "produit")}</span></header><ol class="list">{lis}</ol></article>')
    return f'<div class="grid three">{"".join(columns)}</div>'


def bestseller_finding(data):
    shared = [item for item in data["top"] if item["score"] > 1]
    if shared:
        return f"{plural(len(shared), 'produit')} dans les meilleures ventes de plusieurs enseignes"
    return "Aucun produit commun aux meilleures ventes des enseignes"


def themes_section(data):
    chips = "".join(
        f'<article class="card"><h3>{store(name)}</h3><ul class="chips">{"".join(f"<li>{e(h)}</li>" for h in headings[:12])}</ul></article>'
        for name, headings in data["temps_forts"].items())
    return f'<article class="card">{heatmap(data["themes"])}</article><div class="grid three">{chips}</div>'


def evolution_finding(data, points):
    evo = data["evolution"]
    if evo and (evo["baisses"] or evo["hausses"]):
        return f"{plural(len(evo['baisses']), 'prix')} en baisse, {plural(len(evo['hausses']), 'prix')} en hausse depuis la semaine précédente"
    if len(points) >= 2:
        return "Pression promotionnelle, semaine après semaine"
    return "L'historique démarre avec cette édition"


def evolution_section(data, points):
    parts = []
    if len(points) >= 2:
        parts.append(f'<article class="card"><h3>Part de produits en promotion, semaine après semaine</h3>{line_chart(points)}</article>')
    else:
        parts.append('<article class="card"><p>Cette édition est la première au nouveau format. Dès la prochaine collecte, '
                     'cette section comparera les prix produit par produit, signalera les hausses, les baisses et les nouvelles '
                     'entrées dans les meilleures ventes, et tracera la pression promotionnelle de chaque enseigne.</p></article>')
    evo = data["evolution"]
    if evo:
        def moves(items, title):
            if not items:
                return f'<article class="card"><h3>{title}</h3>{empty("Aucune variation.")}</article>'
            lis = "".join(f'<li><span class="off {"up" if m["variation"] > 0 else "down"}">{"+" if m["variation"] > 0 else "−"}{pct(abs(m["variation"]))}</span>'
                          f'<div><a href="{e(m["produit"]["url"])}">{e(m["produit"]["titre"])}</a><small>{store(m["produit"]["enseigne"])} · '
                          f'{euros(m["avant"])} → {euros(m["apres"])}</small></div></li>' for m in items[:8])
            return f'<article class="card"><h3>{title}</h3><ol class="list">{lis}</ol></article>'
        parts.append(f'<p class="note">{plural(evo["comparables"], "produit")} déjà relevé{"s" if evo["comparables"] > 1 else ""} la semaine précédente.</p>'
                     f'<div class="grid two">{moves(evo["baisses"], "Plus fortes baisses")}{moves(evo["hausses"], "Plus fortes hausses")}</div>')
    return "".join(parts)


def explorer_section(data, csv_name):
    rayons = "".join(f'<option>{e(r)}</option>' for r in RAYONS)
    stores_opts = "".join(f'<option>{e(n)}</option>' for n in ENSEIGNES if any(r["enseigne"] == n for r in data["lignes"]))
    payload = [{"e": r["enseigne"], "s": SLOTS[r["enseigne"]], "t": r["titre"], "m": r.get("marque") or "", "p": r.get("prix"),
                "b": r.get("prix_barre"), "r": r.get("rayon") or "", "l": r["liste"], "n": r.get("note"), "a": r.get("avis"),
                "v": r.get("vendeur") or "", "u": r["url"]} for r in data["lignes"]]
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<article class="card explorer">
  <form class="filters" aria-label="Filtrer les produits">
    <label for="f-q">Recherche<input id="f-q" type="search" name="q" placeholder="Produit, marque, vendeur"></label>
    <label for="f-e">Enseigne<select id="f-e" name="e"><option value="">Toutes</option>{stores_opts}</select></label>
    <label for="f-r">Rayon<select id="f-r" name="r"><option value="">Tous</option>{rayons}</select></label>
    <label class="check" for="f-p"><input id="f-p" type="checkbox" name="promo"> En promotion</label>
    <a class="btn ghost" href="{e(csv_name)}" download>{icon("telecharger")}CSV</a>
  </form>
  <p class="count" aria-live="polite"></p>
  <div class="scroll"><table class="stack products">
    <thead><tr><th scope="col"><button type="button" data-sort="e">Enseigne</button></th><th scope="col"><button type="button" data-sort="t">Produit</button></th>
    <th scope="col"><button type="button" data-sort="m">Marque</button></th><th scope="col"><button type="button" data-sort="r">Rayon ou liste</button></th>
    <th scope="col" class="num"><button type="button" data-sort="p">Prix</button></th><th scope="col" class="num"><button type="button" data-sort="d">Remise</button></th>
    <th scope="col" class="num"><button type="button" data-sort="n">Note</button></th></tr></thead><tbody></tbody></table></div>
  <button type="button" class="btn ghost more" hidden>Afficher plus</button>
  <script type="application/json" class="product-data">{blob}</script>
</article>"""


def coverage_block(data):
    headers = ("Enseigne", "Profil", "État", "Pages", "Produits", "Détail")
    rows = [[store(i["enseigne"]), e(i["profil"]), STATES[i["etat"]], f'{i["pages"]}/{i["pages_prevues"]}', number(i["produits"]),
             e(i["remarque"] or "; ".join(i["erreurs"]) or "–")] for i in data["enseignes"]]
    head = "".join(f'<th scope="col">{h}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f'<td data-l="{headers[k]}">{c}</td>' for k, c in enumerate(row)) + "</tr>" for row in rows)
    return f'<div class="scroll"><table class="stack"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def week_nav(report, weeks, depth):
    ordered = sorted(weeks)
    index = ordered.index(report["semaine"])
    prev = ordered[index - 1] if index else None
    nxt = ordered[index + 1] if index + 1 < len(ordered) else None
    left = f'<a href="{depth}rapports/{prev}/index.html">{icon("retour")}Semaine {week_num(prev)} · {week_short(prev)}</a>' if prev else "<span></span>"
    right = f'<a href="{depth}rapports/{nxt}/index.html">Semaine {week_num(nxt)} · {week_short(nxt)}{icon("suite")}</a>' if nxt else "<span></span>"
    return f'<nav class="weeknav band" aria-label="Semaines voisines">{left}<a href="{depth}archives/index.html">{icon("archives")}Toutes les semaines</a>{right}</nav>'


def dashboard(report, data, points, csv_name, weeks, depth):
    active = data["kpi"]["enseignes_actives"]
    lead = promo_leader(data)
    top_brand = data["marques"][0] if data["marques"] else None
    blocks = [
        hero(report, data, csv_name),
        section("enseignes", f"{active} enseignes sur {data['kpi']['enseignes_suivies']} ont livré des produits cette semaine",
                "Volume relevé, niveau de prix, promotions et part de vendeurs tiers, site par site.", retailer_cards(data)),
        section("rayons", e(rayon_finding(data) or "Fourchettes de prix par rayon"),
                "Les mêmes familles de produits chez plusieurs enseignes. La boîte couvre la moitié centrale des prix, le rond marque la médiane.",
                rayons_section(data), "tint"),
        section("duels", e(duel_finding(data)),
                "Produits portant le même code EAN chez plusieurs enseignes : la comparaison de prix la plus juste.", duels_section(data)),
        section("promotions", e(f"{lead['enseigne']} met {pct(lead['part_promo'])} de ses produits en promotion" if lead else "Promotions et remises"),
                "Un produit est en promotion quand un prix barré supérieur au prix de vente est affiché.", promotions_section(data), "tint"),
        section("marques", e(f"{top_brand[0]} est la marque la plus visible, avec {plural(top_brand[1], 'produit')}" if top_brand else "Marques"),
                "Nombre de produits relevés par marque, toutes listes confondues.", brands_section(data)),
        section("ventes", e(bestseller_finding(data)),
                "Produits présentés dans des blocs « Meilleures ventes », « Top ventes » ou équivalent. La position est un ordre d'affichage, pas un volume.",
                bestsellers_section(data), "tint"),
        section("temps-forts", e(theme_finding(data)),
                "Les titres de section des pages d'accueil, regroupés par thème : ce que chaque enseigne met en avant.", themes_section(data)),
        section("evolution", e(evolution_finding(data, points)), "", evolution_section(data, points), "tint"),
        section("produits", f"Les {number(data['kpi']['produits'])} produits de la semaine",
                "Filtrer, trier et télécharger toutes les observations.", explorer_section(data, csv_name)),
        section("couverture", "Couverture de la collecte", "", coverage_block(data), "tint"),
        week_nav(report, weeks, depth),
    ]
    return "".join(blocks)


def methodology_page():
    rayons = "".join(f"<li><b>{e(r)}</b> : {', '.join(e(n) for n in paths if n in ENSEIGNES)}</li>" for r, paths in RAYONS.items())
    stores = "".join(f"<li><b>{e(n)}</b> ({e(c['domaine'])}), {e(c['profil']).lower()}</li>" for n, c in ENSEIGNES.items())
    return f"""<section class="hero band small"><div class="inner"><h1>Ce que mesure l'observatoire, et ses limites</h1>
<p class="sum">Une lecture hebdomadaire des pages publiques des enseignes de bricolage.</p></div></section>
<section class="band"><div class="inner prose">
<h2>Ce qui est relevé</h2>
<p>Chaque lundi à 9 h (heure de Paris), le collecteur lit le HTML public de la page d'accueil de chaque enseigne et d'un panier de pages rayons.
Pour chaque produit affiché, il garde : titre, marque, code EAN quand il est publié, prix de vente, prix barré, note et nombre d'avis,
vendeur (enseigne ou vendeur tiers), badges commerciaux, liste d'origine et position d'affichage.</p>
<h3>Enseignes suivies</h3><ul>{stores}</ul>
<h3>Rayons comparés</h3><ul>{rayons}</ul>
<p>Leroy Merlin est volontairement exclu du périmètre.</p>
<h2>Comment lire les indicateurs</h2>
<ul>
<li><b>Prix médian et fourchettes</b> : produits listés en première page d'un rayon, dans l'ordre d'affichage par défaut. Ils décrivent l'offre mise en avant, pas tout le catalogue.</li>
<li><b>Promotion</b> : prix barré strictement supérieur au prix de vente. La remise est l'écart rapporté au prix barré.</li>
<li><b>Duels de prix</b> : même code EAN chez au moins deux enseignes, la seule comparaison à périmètre strictement identique.</li>
<li><b>Meilleures ventes</b> : produits d'un bloc intitulé « Meilleures ventes » ou équivalent. Aucun volume de vente n'est connu.</li>
<li><b>Temps forts</b> : titres de section de la page d'accueil, classés par mots-clés dans huit thèmes.</li>
<li><b>Vendeurs tiers</b> : part des produits vendus par un autre vendeur que l'enseigne.</li>
</ul>
<h2>Règles de collecte</h2>
<ul>
<li>Seul le HTML public est lu, sans compte ni API privée. Le robot s'identifie (<code>ObservatoireBricolage</code>), respecte <code>robots.txt</code> et espace ses requêtes d'au moins 1,5 seconde.</li>
<li>Un site protégé par un dispositif anti-robot (Cloudflare, captcha, refus 403) est noté « inaccessible ». La collecte ne contourne pas ces protections.</li>
<li>Les prix peuvent dépendre du magasin, de la région ou d'une carte de fidélité : seuls les prix affichés par défaut à un visiteur anonyme sont relevés.</li>
</ul>
<h2>Application</h2>
<p>Le site s'installe comme une application (bouton « Installer l'app », ou « Ajouter à l'écran d'accueil » sur iPhone).
Les dernières semaines restent consultables hors connexion.</p>
</div></section>"""


def archives_page(reports, analyses, points):
    cards = []
    for r in reports:
        data = analyses[r["semaine"]]
        k = data["kpi"]
        lead = promo_leader(data)
        cards.append(f"""<li><a class="card week" href="../rapports/{r['semaine']}/index.html">
  <span class="wk">{icon("calendrier", "ic wkic")}Semaine {week_num(r['semaine'])}<small>{e(cap(week_range(r['semaine'])))}</small><small>Relevé le {e(short_date(r))}</small></span>
  <span class="wf"><b>{number(k['produits'])}</b> produits</span>
  <span class="wf"><b>{pct(k['part_promo'])}</b> en promo</span>
  <span class="wf"><b>{number(k['duels'])}</b> duels EAN</span>
  <span class="wf"><b>{k['enseignes_actives']}/{k['enseignes_suivies']}</b> enseignes</span>
  <span class="wl">{e(headline(data))}{f" · promotions les plus fréquentes : {e(lead['enseigne'])}" if lead else ""}</span>
</a><a class="dl" href="../rapports/{r['semaine']}/produits.csv" download>{icon("telecharger", "ic sm")}CSV</a></li>""")
    trend = (f'<section class="band tint"><div class="inner"><h2>Pression promotionnelle par semaine</h2>{line_chart(points)}</div></section>'
             if len(points) >= 2 else "")
    listing = f'<ul class="weeks">{"".join(cards)}</ul>' if cards else empty("Aucun rapport publié.")
    return (f'<section class="hero band small"><div class="inner"><h1>Toutes les semaines</h1>'
            f'<p class="sum">{plural(len(reports), "édition")} archivée{"s" if len(reports) > 1 else ""}. '
            f'Les {PRECACHE_WEEKS} dernières restent consultables hors connexion dans l\'application.</p></div></section>'
            f'<section class="band"><div class="inner">{listing}</div></section>{trend}')


def offline_page():
    return ('<section class="hero band small"><div class="inner"><h1>Pas de connexion</h1>'
            '<p class="sum">Cette page n\'a pas encore été enregistrée sur cet appareil. Les semaines déjà ouvertes restent disponibles.</p>'
            '<div class="actions"><a class="btn" href="index.html">{icon("rapport")}Dernier rapport</a><a class="btn ghost" href="archives/index.html">{icon("archives")}Archives</a></div></div></section>')


# --- PWA ---------------------------------------------------------------------------

def manifest():
    return json.dumps({
        "name": APP, "short_name": "Observatoire", "lang": "fr", "dir": "ltr",
        "description": "Veille concurrentielle hebdomadaire du bricolage : prix, promotions, marques et temps forts.",
        "id": "./", "start_url": "./index.html", "scope": "./", "display": "standalone",
        "display_override": ["standalone", "minimal-ui"], "orientation": "any",
        "background_color": "#ffffff", "theme_color": "#78be20", "categories": ["business", "productivity"],
        "icons": [
            {"src": "icones/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "icones/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "icones/icone-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Dernier rapport", "url": "./index.html", "icons": [{"src": "icones/icone-192.png", "sizes": "192x192"}]},
            {"name": "Archives", "url": "./archives/index.html", "icons": [{"src": "icones/icone-192.png", "sizes": "192x192"}]},
        ],
    }, ensure_ascii=False, indent=1)


def service_worker(files, version):
    return f"""// Généré par scripts/construire.py : ne pas modifier à la main.
const VERSION = "{version}";
const SHELL = {json.dumps(files, ensure_ascii=False)};
const CACHE = "observatoire-" + VERSION;

self.addEventListener("install", (event) => {{
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key.startsWith("observatoire-") && key !== CACHE).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
}});

self.addEventListener("fetch", (event) => {{
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (request.mode === "navigate") {{
    // Pages : réseau d'abord pour avoir le rapport frais, cache en secours, page hors ligne sinon.
    event.respondWith(fetch(request).then((response) => {{
      if (response.ok) {{ const copy = response.clone(); caches.open(CACHE).then((cache) => cache.put(request, copy)); }}
      return response;
    }}).catch(async () => (await caches.match(request, {{ ignoreSearch: true }}))
      || (await caches.match(new URL("index.html", request.url).href))
      || caches.match(new URL("offline.html", self.registration.scope).href)));
    return;
  }}
  // Fichiers : cache d'abord, puis réseau (et mise en cache).
  event.respondWith(caches.match(request).then((cached) => cached || fetch(request).then((response) => {{
    if (response.ok) {{ const copy = response.clone(); caches.open(CACHE).then((cache) => cache.put(request, copy)); }}
    return response;
  }})));
}});
"""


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
    write_icons(output / "icones")

    def write(path, content):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    weeks = [r["semaine"] for r in reports]
    by_week = sorted(reports, key=lambda r: r["semaine"])
    points = history(reports)
    analyses = {r["semaine"]: analyse(r, by_week[i - 1] if i else None) for i, r in enumerate(by_week)}
    latest_week = latest["semaine"] if latest else None

    for report in reports:
        week = report["semaine"]
        data = analyses[week]
        base = f"rapports/{week}"
        write(f"{base}/produits.csv", export_csv(data["lignes"]))
        upto = [p for p in points if p["semaine"] <= week]
        write(f"{base}/index.html", page(week_label(report), dashboard(report, data, upto, "produits.csv", weeks, "../../"),
                                         "../../", "archives", True, weeks, week))

    if latest:
        content = dashboard(latest, analyses[latest_week], points, f"rapports/{latest_week}/produits.csv", weeks, "")
        write("index.html", page("Dernier rapport", content, "", "home", True, weeks, latest_week))
    else:
        write("index.html", page("Dernier rapport", '<section class="hero band small"><div class="inner"><h1>La veille démarre bientôt</h1>'
                                 '<p class="sum">Aucun rapport publié. La première collecte alimentera ce tableau de bord.</p></div></section>',
                                 current="home"))
    write("archives/index.html", page("Archives", archives_page(reports, analyses, points), "../", "archives", weeks=weeks, week=latest_week))
    write("methodologie.html", page("Méthodologie", methodology_page(), "", "methode", weeks=weeks, week=latest_week))
    write("offline.html", page("Hors connexion", offline_page()))
    write("manifest.webmanifest", manifest())

    shell = ["./", "index.html", "archives/index.html", "methodologie.html", "offline.html", "manifest.webmanifest",
             "assets/site.css", "assets/site.js"] + [f"icones/{p.name}" for p in sorted((output / "icones").glob("*.png"))]
    shell += [f"rapports/{w}/index.html" for w in weeks[:PRECACHE_WEEKS]]
    digest = hashlib.sha256()
    for path in sorted(output.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(output).as_posix().encode())
            digest.update(path.read_bytes())
    write("sw.js", service_worker(shell, digest.hexdigest()[:12]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    parser.add_argument("--sortie", type=Path, default=ROOT / "_site")
    args = parser.parse_args()
    build(args.rapports, args.sortie)
