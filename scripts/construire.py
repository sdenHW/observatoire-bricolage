"""Construit les pages statiques à partir des rapports JSON."""
import argparse
from datetime import datetime
from html import escape
import json
from pathlib import Path
import shutil

from veille import ENSEIGNES, LIMIT, ROOT, source_url, week_id

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet",
          "août", "septembre", "octobre", "novembre", "décembre")


def short_date(report):
    day = datetime.fromisoformat(report["collecte"])
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def week_label(report):
    year, week = report["semaine"].split("-W")
    return f"Semaine {int(week)} · {year}"


def page(title, content, depth="", current=""):
    def nav(text, path, selected):
        active = ' aria-current="page"' if selected == current else ""
        return f'<a href="{depth}{path}"{active}>{text}</a>'
    return f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Veille concurrentielle hebdomadaire sur le bricolage en France.">
  <meta name="theme-color" content="#122016">
  <title>{escape(title)} · Observatoire Bricolage</title>
  <link rel="stylesheet" href="{depth}assets/site.css">
</head>
<body>
  <a class="skip" href="#contenu">Aller au contenu</a>
  <header class="masthead">
    <div class="wrap header-inner">
      <a class="brand" href="{depth}index.html"><span class="brand-mark" aria-hidden="true"></span>
        Observatoire <strong>Bricolage</strong></a>
      <nav aria-label="Navigation principale">
        {nav("Dernière veille", "index.html", "home")}
        {nav("Archives", "archives/index.html", "archives")}
      </nav>
    </div>
  </header>
  <main id="contenu">{content}</main>
  <footer class="footer"><div class="wrap footer-inner">
    <span>Observatoire Bricolage</span>
    <a href="{depth}index.html#methodologie">Méthodologie</a>
  </div></footer>
</body>
</html>
"""


def hero(title, description, label, action="", meta=""):
    return f"""<section class="hero"><div class="wrap hero-inner">
  <div class="hero-pattern" aria-hidden="true"></div>
  <div class="eyebrow"><span class="dot"></span>{label}</div>
  <h1>{title}</h1>
  <p>{description}</p>
  {action}
  {meta}
</div></section>"""


ICONS = {
    "chart": '<path d="M3 3v18h18M8 16v-3m5 3V9m5 7V5"/>',
    "store": '<path d="M4 10v10h16V10M3 10l2-6h14l2 6M3 10h18M9 20v-6h6v6"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
    "trophy": '<path d="M8 4h8v8a4 4 0 0 1-8 0V4Zm0 2H4v2a4 4 0 0 0 4 4m8-6h4v2a4 4 0 0 1-4 4m-4 4v4m-4 0h8"/>',
    "grid": '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
    "external": '<path d="M13 5h6v6m0-6-9 9M9 5H5v14h14v-4"/>',
}


def icon(name):
    return (f'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" focusable="false">{ICONS[name]}</svg>')


def overview(report):
    if not report:
        return ""
    items = report["classement"]
    total, stores = len(items), len(ENSEIGNES)
    visited = sum(row["pages"] > 0 for row in report["couverture"].values())
    shared = sum(item["score"] > 1 for item in items)
    metrics = [
        ("chart", str(total), "Produit classé" if total == 1 else "Produits classés"),
        ("store", f"{visited}/{stores}", "Enseignes consultées"),
        ("layers", str(shared), "Produits cités par plusieurs enseignes"),
    ]
    cards = "".join(
        f'<div class="metric"><span class="icon-tile">{icon(symbol)}</span>'
        f'<div><dt>{label}</dt><dd>{value}</dd></div></div>'
        for symbol, value, label in metrics
    )
    if not items:
        return f'<section class="overview" aria-labelledby="titre-synthese"><h2 id="titre-synthese">À retenir</h2><dl class="metrics">{cards}</dl></section>'

    counts = dict.fromkeys(ENSEIGNES, 0)
    for item in items:
        for source in item["sources"]:
            counts[source["enseigne"]] += 1
    ordered_counts = sorted(counts.items(), key=lambda row: -row[1])
    bars = "".join(
        f'<li><span>{escape(name)}</span><meter min="0" max="{total}" value="{count}" '
        f'aria-label="{escape(name)} : {count} produit{"s" if count != 1 else ""} sur {total}"></meter>'
        f'<strong>{count}</strong></li>'
        for name, count in ordered_counts
    )
    first, first_count = ordered_counts[0]
    if first_count > ordered_counts[1][1]:
        insight = (f'<strong>{escape(first)}</strong> est citée pour '
                   f'<strong>{first_count} produit{"s" if first_count != 1 else ""} sur {total}</strong>.')
    else:
        ties = [name for name, count in ordered_counts if count == first_count]
        if len(ties) == stores:
            insight = f'Les {stores} enseignes sont à égalité, avec <strong>{first_count} sur {total}</strong> chacune.'
        else:
            names = ", ".join(ties[:-1]) + f" et {ties[-1]}"
            insight = (f'<strong>{escape(names)}</strong> sont à égalité, avec '
                       f'<strong>{first_count} sur {total}</strong> chacune.')
    note = ("Chaque produit de cette édition apparaît chez une seule enseigne dans le relevé."
            if not shared else "Un même produit peut apparaître dans plusieurs barres.")
    highlights = "".join(
        f'<li><span class="rank-number" aria-hidden="true">{i:02}</span><div>'
        f'<a href="{escape(item["sources"][0]["produit_url"], quote=True)}">{escape(item["produit"])}</a>'
        f'<small>{escape(" · ".join(source["enseigne"] for source in item["sources"]))}</small></div></li>'
        for i, item in enumerate(items[:3], 1)
    )
    return f"""<section class="overview" aria-labelledby="titre-synthese">
      <h2 id="titre-synthese">À retenir</h2>
      <dl class="metrics">{cards}</dl>
      <div class="insights">
        <section class="panel spotlight">
          <h3>{icon("trophy")} {("Les 3 premiers du classement" if len(items) >= 3 else "En tête du classement")}</h3>
          <ol class="highlights">{highlights}</ol>
        </section>
        <section class="panel distribution">
          <h3>{icon("chart")} Produits cités par enseigne</h3>
          <p class="insight">{insight}</p>
          <ul class="bars">{bars}</ul>
          <p class="data-note">{note}</p>
        </section>
      </div>
    </section>"""


def infographic(report, expanded=False):
    items = report["classement"] if report else []
    if not items:
        message = ("Aucun produit avec un signal explicite sur les pages consultées."
                   if report else "La première collecte alimentera le classement hebdomadaire.")
        return f"""<section class="panel empty" id="classement" aria-label="Classement">
          <span class="icon-tile">{icon("grid")}</span>
          <strong>Aucun produit classé</strong><p>{message}</p>
        </section>"""
    entries = []
    for position, item in enumerate(items, 1):
        links = "".join(
            f'<a href="{escape(source["url"], quote=True)}" class="source" '
            f'title="{escape(source["signal"], quote=True)} · position {source["position"]}">'
            f'{escape(source["enseigne"])} {icon("external")}</a>'
            for source in item["sources"]
        )
        product_url = escape(item["sources"][0]["produit_url"], quote=True)
        entries.append(f"""<li class="product-card">
          <span class="rank-number">N° {position:02}</span>
          <strong><a href="{product_url}">{escape(item["produit"])}</a></strong>
          <div class="sources">{links}</div>
        </li>""")
    open_attribute = " open" if expanded else ""
    return f"""<section class="panel chart" id="classement" aria-labelledby="titre-classement">
      <h2 id="titre-classement" class="panel-heading">{icon("grid")} Produits et sources</h2>
      <details class="product-details"{open_attribute}>
        <summary>{len(items)} produit{"s" if len(items) != 1 else ""} classé{"s" if len(items) != 1 else ""}<span class="disclosure" aria-hidden="true"></span></summary>
        <ol class="ranking">{"".join(entries)}</ol>
      </details>
    </section>"""


def retailers(report):
    coverage = report["couverture"] if report else {}
    labels = {"ok": "Consultée", "partiel": "Collecte partielle", "indisponible": "Indisponible"}
    rows = []
    for name in ENSEIGNES:
        observation = coverage.get(name)
        state = labels[observation["etat"]] if observation else "En attente"
        count = ""
        if observation and observation["etat"] != "indisponible":
            checked, signals = observation["pages"], observation["signaux"]
            count = f'<small>{checked} page{"s" if checked != 1 else ""} · {signals} {"signal" if signals == 1 else "signaux"}</small>'
        rows.append(f'<li><span><strong>{name}</strong>{count}</span><span class="state">{state}</span></li>')
    return '<ul class="retailers">' + "".join(rows) + '</ul>'


def methodology():
    return """<section class="panel methods" id="methodologie">
      <h2>Méthodologie</h2>
      <p>Un signal est un libellé public comme « Meilleures ventes » ou « Produits populaires »,
      affiché sur une fiche ou dans une liste de produits. Le relevé mesure la présence de ces signaux.
      Les volumes de vente sont inconnus.</p>
      <p>Les intitulés normalisés identiques sont regroupés. Chaque enseigne compte une fois par
      produit. La position d’affichage dans une liste, puis l’ordre alphabétique, départagent
      les égalités. Seuls les produits documentés sont affichés.</p>
    </section>"""


def dashboard(report, action="", expanded=False):
    edition = f'<p class="edition">Relevé du {short_date(report)} {action}</p>' if report else ""
    return f"""<div class="wrap dashboard">
      <div class="section-bar">{edition}</div>
      {overview(report)}
      {infographic(report, expanded)}
      <aside class="report-context" aria-label="Périmètre et méthode">
        <section class="panel scope"><h2>{icon("store")} Enseignes suivies</h2>{retailers(report)}</section>
        {methodology()}
      </aside>
    </div>"""


def load_reports(directory):
    reports = []
    for path in sorted(directory.glob("*.json"), reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        if report["semaine"] != path.stem or week_id(datetime.fromisoformat(report["collecte"])) != path.stem:
            raise ValueError(f"Semaine incohérente dans {path.name}.")
        if (set(report["couverture"]) != set(ENSEIGNES) or len(report["classement"]) > LIMIT
                or any(row["etat"] not in {"ok", "partiel", "indisponible"}
                       or any(type(row[key]) is not int or row[key] < 0 for key in ("pages", "signaux"))
                       for row in report["couverture"].values())):
            raise ValueError(f"Couverture ou classement invalide dans {path.name}.")
        for item in report["classement"]:
            sources = item["sources"]
            stores = {source["enseigne"] for source in sources}
            if (not item["produit"] or not 1 <= item["score"] == len(sources) == len(stores) <= len(ENSEIGNES)
                    or any(name not in ENSEIGNES for name in stores)
                    or any(type(source["position"]) is not int or source["position"] < 1
                           or any(not source_url(source[field], ENSEIGNES[source["enseigne"]])
                                  for field in ("url", "produit_url")) for source in sources)):
                raise ValueError(f"Sources invalides dans {path.name}.")
        reports.append(report)
    return reports


def build(directory, output):
    reports = load_reports(directory)
    latest = next(iter(reports), None)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "assets", output / "assets", dirs_exist_ok=True)

    def write(path, html):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")

    title = "La veille bricolage"
    if latest:
        intro = "Les produits repérés dans les sélections et classements publics des enseignes de bricolage."
        label = week_label(latest)
        action = (f'<a class="button" href="rapports/{latest["semaine"]}/index.html">Consulter le rapport '
                  '<span aria-hidden="true">↗</span></a>')
        graphic = f'<a href="rapports/{latest["semaine"]}/infographie.html">Ouvrir l’infographie</a>'
        meta = ""
    else:
        intro = ("Les signaux publics de popularité des produits de bricolage "
                 "relevés chaque lundi auprès de cinq enseignes françaises.")
        label, graphic, meta = "Veille concurrentielle", "", '<div class="hero-meta">Première édition en préparation</div>'
        action = '<a class="button" href="#classement">Voir le classement <span aria-hidden="true">↓</span></a>'
    write("index.html", page(title, hero(title, intro, label, action, meta)
                            + dashboard(latest, graphic), current="home"))

    history = "".join(
        f'<li><a href="../rapports/{report["semaine"]}/index.html"><strong>{week_label(report)}</strong>'
        f'<span>{short_date(report)}</span><span aria-hidden="true">↗</span></a></li>'
        for report in reports
    )
    archives = (f'<ul class="history">{history}</ul>' if history
                else '<div class="empty"><strong>Aucun rapport publié</strong>'
                     '<p>La première édition apparaîtra dans cet historique.</p></div>')
    write("archives/index.html", page("Archives", hero(
        "Archives", "Les rapports de veille et leurs infographies, semaine par semaine.",
        "Historique hebdomadaire",
    ) + f'<div class="wrap archive-content"><section class="panel">{archives}</section></div>',
        "../", "archives"))

    for report in reports:
        label = week_label(report)
        base = f'rapports/{report["semaine"]}'
        jump = '<a class="button" href="infographie.html">Ouvrir l’infographie <span aria-hidden="true">↗</span></a>'
        write(f"{base}/index.html", page(label, hero(
            label, "Les signaux publics de popularité relevés cette semaine.", "Rapport hebdomadaire", jump
        ) + dashboard(report, expanded=True), "../../", "archives"))
        graphic_title = f"Top {LIMIT} bricolage"
        back = '<a class="button" href="index.html">Consulter le rapport</a>'
        write(f"{base}/infographie.html", page(f"Infographie · {label}",
              hero(graphic_title, "Les produits repérés dans les sélections et classements publics.",
                   f"Infographie · {label}", back)
              + dashboard(report, expanded=True), "../../"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    parser.add_argument("--sortie", type=Path, default=ROOT / "_site")
    args = parser.parse_args()
    build(args.rapports, args.sortie)
