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


def infographic(report, standalone=False):
    items = report["classement"] if report else []
    if not items:
        message = ("Aucun produit avec un signal explicite sur les pages consultées."
                   if report else "La première collecte alimentera le classement hebdomadaire.")
        body = f"""<div class="empty">
          <span class="empty-mark" aria-hidden="true"><i></i><i></i><i></i></span>
          <strong>Aucun produit classé</strong><p>{message}</p>
        </div>"""
    else:
        entries = []
        for item in items:
            score = item["score"]
            links = ", ".join(
                f'<a href="{escape(source["url"], quote=True)}" '
                f'title="{escape(source["signal"], quote=True)} · position {source["position"]}">'
                f'{escape(source["enseigne"])}</a>'
                for source in item["sources"]
            )
            product_url = escape(item["sources"][0]["produit_url"], quote=True)
            entries.append(f"""<li>
              <div class="product"><strong><a href="{product_url}">{escape(item["produit"])}</a></strong><span>{links}</span></div>
              <div class="measure"><meter min="0" max="{len(ENSEIGNES)}" value="{score}"
                aria-label="{score} enseignes sur {len(ENSEIGNES)}"></meter>
                <span>{score}/{len(ENSEIGNES)}</span></div>
            </li>""")
        body = '<ol class="ranking">' + "\n".join(entries) + '</ol>'
    heading = "h1" if standalone else "h2"
    return f"""<section class="panel chart" id="classement" aria-labelledby="titre-classement">
      <div class="panel-head"><div class="eyebrow">Infographie hebdomadaire</div>
      <{heading} id="titre-classement">Top {LIMIT} des produits repérés</{heading}>
      <p>Nombre d’enseignes ayant affiché un signal public de popularité pour chaque produit.</p></div>
      {body}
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


def dashboard(report, action=""):
    edition = ""
    if report:
        edition = f'<p class="edition">Relevé du {short_date(report)} {action}</p>'
    return f"""<div class="wrap dashboard">
      <div class="section-bar"><h2>Vue d’ensemble</h2>{edition}</div>
      <div class="dashboard-grid">
        {infographic(report)}
        <aside aria-label="Périmètre et méthode">
          <section class="panel scope"><h2>Enseignes suivies</h2>{retailers(report)}</section>
          {methodology()}
        </aside>
      </div>
    </div>"""


def describe(report):
    count = len(report["classement"])
    observed = sum(row["etat"] != "indisponible" for row in report["couverture"].values())
    text = (f"{count} produit{'s' if count != 1 else ''} classé{'s' if count != 1 else ''} "
            f"sur les pages accessibles de {observed} enseigne{'s' if observed != 1 else ''}.")
    if report["classement"]:
        lead = report["classement"][0]
        if count > 1 and lead["score"] > report["classement"][1]["score"]:
            text += f" {escape(lead['produit'])} arrive en tête ({lead['score']}/{len(ENSEIGNES)} enseignes)."
    with_signals = sum(row["signaux"] > 0 for row in report["couverture"].values())
    if with_signals:
        text += f" Des signaux de popularité ont été relevés chez {with_signals} enseigne{'s' if with_signals != 1 else ''}."
    return text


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
        intro = describe(latest)
        label = week_label(latest)
        action = (f'<a class="button" href="rapports/{latest["semaine"]}/index.html">Consulter le rapport '
                  '<span aria-hidden="true">↗</span></a>')
        graphic = f'<a href="rapports/{latest["semaine"]}/infographie.html">Ouvrir l’infographie</a>'
        meta = f'<div class="hero-meta">Publié le {short_date(latest)}</div>'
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
            label, describe(report), "Rapport hebdomadaire", jump
        ) + dashboard(report), "../../", "archives"))
        write(f"{base}/infographie.html", page(f"Infographie · {label}",
              f'<div class="wrap archive-content"><p class="edition"><a href="index.html">{label}</a>'
              f' · Relevé du {short_date(report)}</p>{infographic(report, standalone=True)}</div>', "../../"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    parser.add_argument("--sortie", type=Path, default=ROOT / "_site")
    args = parser.parse_args()
    build(args.rapports, args.sortie)
