from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import construire as site
from analyse import analyse, bestsellers, price_duels, theme_of
from veille import (ENSEIGNES, VERSION, PublicPages, collect, page_rows, record, scheduled_slot,
                    to_price, week_id)

CASTO = "https://www.castorama.fr/"
LECLERC = "https://www.e.leclerc/cat/perceuse"
DATE = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)


def row(enseigne, titre, prix=None, barre=None, ean=None, kind="rayon", rayon="Perceuses-visseuses", position=1, **extra):
    domain = ENSEIGNES[enseigne]["domaine"]
    return record(enseigne, f"https://www.{domain}/", rayon if kind == "rayon" else "Meilleures ventes", kind, position,
                  titre=titre, url=f"https://www.{domain}/p/{abs(hash(titre))}", prix=prix, prix_barre=barre,
                  ean=ean, rayon=rayon if kind == "rayon" else None, **extra)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.local = []

    def handle_starttag(self, tag, attrs):
        self.local.extend(value for key, value in attrs if value
                          and (key in {"href", "src"} or (tag == "option" and key == "value" and value.endswith(".html")))
                          and not value.startswith(("https://", "#")))


class ExtractionTests(unittest.TestCase):
    def test_prices_are_parsed_in_french_formats(self):
        self.assertEqual(to_price("349,90 €"), 349.9)
        self.assertEqual(to_price("1 299,00 €"), 1299.0)
        self.assertEqual(to_price("1 299 €"), 1299.0)
        self.assertEqual(to_price("Prix 79,90€"), 79.9)
        self.assertIsNone(to_price("Voir le produit"))
        self.assertEqual(to_price(59.9), 59.9)

    def test_castorama_cards_keep_price_promo_rating_and_seller(self):
        markup = """<main>
          <div data-testid="tile-carousel-wrapper"><h2>Nos meilleures ventes</h2>
            <div data-testid="product" data-ean="3516215056840">
              <a data-testid="product-link" href="/radiateur-kiruna/3516215056840_CAFR.prd?x=1">
              <span data-testid="roundel">Promotion*</span>
              <h3 data-testid="product-name">Radiateur électrique 1500W, Carrera Kiruna</h3>
              <p data-testid="seller-info">Vendu et expédié par <span>Castorama</span></p>
              <span class="sr-only">Évaluation du produit: 4.1 étoiles sur 5 à partir de 20 évaluations</span>
              <span data-testid="product-price">59<!-- -->,<!-- -->90 €</span>
              <span data-testid="was-price">79,90 €</span></a>
            </div>
          </div>
          <div data-testid="tile-carousel-wrapper"><h2>Nos promotions</h2>
            <div data-testid="product" data-ean="123"><a data-testid="product-link" href="/autre/1_CAFR.prd">
              <h3 data-testid="product-name">Visseuse</h3><span data-testid="product-price">20 €</span></a></div>
          </div></main>"""
        rows, themes = page_rows(markup, CASTO, "Castorama")
        top = [r for r in rows if r["type"] == "top"]
        self.assertEqual(len(top), 1)
        item = top[0]
        self.assertEqual((item["prix"], item["prix_barre"], item["note"], item["avis"]), (59.9, 79.9, 4.1, 20))
        self.assertEqual(item["ean"], "3516215056840")
        self.assertEqual(item["marque"], "Carrera")
        self.assertEqual(item["badges"], ["Promotion"])
        self.assertEqual(item["url"], CASTO + "radiateur-kiruna/3516215056840_CAFR.prd")
        self.assertEqual([r["type"] for r in rows if r["liste"] == "Nos promotions"], ["accueil"])
        self.assertIn("Nos meilleures ventes", themes)

    def test_leclerc_cards_read_striked_price_brand_and_marketplace_seller(self):
        markup = """<main><article data-product-card data-ean="3760381652409">
          <h3><a href="/fp/radiateur-irina-3760381652409" title="Radiateur électrique Irina 1500w">Radiateur</a></h3>
          <p>Bestherm</p><span>BON PLAN</span>
          <div slot="price-striked-content">Prix barré 119,00€, nouveau prix 99,00€, remise 17 %</div>
          <p>Vendu par NEXECOM</p><p>Autre offre dispo dès 109,99€</p>
          <p>Le produit a une évaluation de 4.7 sur 5, 3 avis</p></article></main>"""
        rows, _ = page_rows(markup, LECLERC, "E.Leclerc", "Radiateurs électriques")
        self.assertEqual(len(rows), 1)
        item = rows[0]
        self.assertEqual((item["prix"], item["prix_barre"], item["marque"], item["vendeur"]), (99.0, 119.0, "Bestherm", "NEXECOM"))
        self.assertEqual((item["note"], item["avis"], item["badges"]), (4.7, 3, ["BON PLAN"]))
        self.assertEqual(page_rows(markup, "https://www.e.leclerc/", "E.Leclerc")[0], [])

    def test_bricodepot_reads_embedded_nuxt_sliders(self):
        def devalue(value):
            table = []

            def add(item):
                table.append(None)
                index = len(table) - 1
                if isinstance(item, dict):
                    table[index] = {key: add(child) for key, child in item.items()}
                elif isinstance(item, list):
                    table[index] = ["Reactive", add(item[0])] if item and item[0] == "__reactive__" else [add(child) for child in item]
                else:
                    table[index] = item
                return index
            add(value)
            return table
        product = {"name": "Radiateur Carrera 2500W", "url_path_full": "/p/3516215056628/radiateur-carrera",
                   "ean_code": "3516215056628", "brand_name": [{"name": "Carrera"}], "labels": [{"title": "Arrivages"}],
                   "price_range": {"minimum_price_including_tax": {"final_price": {"value": 109}, "regular_price": {"value": 129}}}}
        table = devalue({"data": {'productSlider-{"sku":1}': [product]}})
        markup = (f'<main><h2>Nos solutions pour rester au chaud</h2><a href="/p/3516215056628/radiateur-carrera">x</a></main>'
                  f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(table)}</script>')
        rows, _ = page_rows(markup, "https://www.bricodepot.fr/", "Brico Dépôt")
        self.assertEqual(len(rows), 1)
        item = rows[0]
        self.assertEqual((item["prix"], item["prix_barre"], item["marque"], item["ean"]), (109.0, 129.0, "Carrera", "3516215056628"))
        self.assertEqual(item["liste"], "Nos solutions pour rester au chaud")
        self.assertEqual(item["badges"], ["Arrivages"])

    def test_lidl_grid_data_gives_price_old_price_and_brand(self):
        item = {"title": " Perceuse-visseuse sans fil 20 V", "fullTitle": "PARKSIDE® Perceuse-visseuse sans fil 20 V",
                "brand": {"name": "PARKSIDE®"}, "price": {"price": 49.99, "oldPrice": 59.99}, "havingPrice": True,
                "canonicalUrl": "/p/parkside-perceuse/p100409263"}
        markup = f"<main><div data-grid-data='{json.dumps(item)}'></div></main>"
        page = "https://www.lidl.fr/h/outils-sans-fil/h10067531"
        rows, _ = page_rows(markup, page, "Lidl", "Perceuses-visseuses")
        self.assertEqual((rows[0]["titre"], rows[0]["prix"], rows[0]["prix_barre"], rows[0]["marque"]),
                         ("Perceuse-visseuse sans fil 20 V", 49.99, 59.99, "Parkside"))
        self.assertEqual(rows[0]["url"], "https://www.lidl.fr/p/parkside-perceuse/p100409263")
        self.assertEqual(page_rows(markup, "https://www.lidl.fr/", "Lidl")[0], [])

    def test_action_card_gives_price_ean_and_reviews(self):
        markup = """<main><div data-testid="product-card"><a data-testid="product-card-link" href="/fr-fr/p/3224761/ampoule-led/">
          <img data-testid="product-card-image" srcset="https://asset.action.com/image/upload/w_128/3224761_8718964315352-111_01_x.webp 128w">
          <span data-testid="product-card-title">Ampoule LED Philips</span><span data-testid="product-card-description">7 watts</span>
          <span data-testid="product-card-rating">5 sur 5 (4)</span>
          <span data-testid="product-card-price-whole">3</span><span data-testid="product-card-price-fractional">79</span></a></div></main>"""
        rows, _ = page_rows(markup, "https://www.action.com/fr-fr/c/bricolage/eclairage/", "Action", "Ampoules LED")
        self.assertEqual((rows[0]["titre"], rows[0]["prix"], rows[0]["ean"], rows[0]["avis"], rows[0]["marque"]),
                         ("Ampoule LED Philips 7 watts", 3.79, "8718964315352", 4, "Philips"))

    def test_rows_outside_the_domain_are_dropped(self):
        markup = """<main><div data-testid="tile-carousel-wrapper"><h2>Top ventes</h2>
          <div data-testid="product"><a data-testid="product-link" href="https://example.com/x.prd">
          <h3 data-testid="product-name">Produit externe</h3></a></div></div></main>"""
        self.assertEqual(page_rows(markup, CASTO, "Castorama")[0], [])

    def test_robots_and_redirects_remain_on_the_official_domain(self):
        client = PublicPages("castorama.fr")
        with patch.object(client, "request", return_value="User-agent: *\nDisallow: /prive/*\n") as get:
            with self.assertRaisesRegex(ValueError, "robots.txt"):
                client.get(CASTO + "prive/test")
            get.assert_called_once_with(CASTO + "robots.txt")
        with self.assertRaisesRegex(ValueError, "domaine"):
            client.get("https://www.castorama.fr@example.com/")
        with self.assertRaisesRegex(ValueError, "domaine"):
            client.get("https://www.castorama.fr.evil.example/")

    def test_all_unavailable_keeps_existing_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "2026-W51.json"
            path.write_text("{}")
            with patch("veille.scrape", return_value=({"etat": "indisponible"}, [], [])):
                with self.assertRaisesRegex(RuntimeError, "Aucune enseigne"):
                    collect(DATE, path.parent)
            self.assertEqual(path.read_text(), "{}")

    def test_rayon_filter_drops_accessories(self):
        page = """<main>{}</main>""".format("".join(
            f'<div data-testid="product" data-ean="{i}"><a data-testid="product-link" href="/n/{i}_CAFR.prd">'
            f'<h3 data-testid="product-name">{title}</h3><span data-testid="product-price">{i},00 €</span></a></div>'
            for i, title in ((10, "Nettoyeur haute pression K4"), (11, "Pistolet pour nettoyeur haute pression"), (12, "Tondeuse"))))
        client_get = patch("veille.PublicPages.get", return_value=(page, CASTO + "n.cat"))
        with client_get, patch.dict("veille.ENSEIGNES", {"Castorama": dict(ENSEIGNES["Castorama"], pages=())}):
            import veille
            status, rows, _ = veille.scrape("Castorama")
        nettoyeurs = [r["titre"] for r in rows if r["rayon"] == "Nettoyeurs haute pression"]
        self.assertEqual(nettoyeurs, ["Nettoyeur haute pression K4"])
        self.assertEqual(status["etat"], "ok")

    def test_iso_week_and_paris_schedule_in_winter_and_summer(self):
        summer = datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc)
        self.assertEqual(week_id(datetime(2021, 1, 1, tzinfo=timezone.utc)), "2020-W53")
        self.assertTrue(scheduled_slot(DATE, "0 8 * * 1"))
        self.assertFalse(scheduled_slot(DATE, "0 7 * * 1"))
        self.assertTrue(scheduled_slot(summer, "0 7 * * 1"))
        self.assertFalse(scheduled_slot(summer, "0 8 * * 1"))


class AnalysisTests(unittest.TestCase):
    def test_duels_compare_identical_ean_and_count_ties(self):
        rows = [row("Castorama", "Kärcher K4", 199.9, ean="4066529154606"),
                row("E.Leclerc", "Karcher K 4", 227.5, ean="4066529154606"),
                row("Castorama", "Bosch EasyImpact", 49.9, ean="4059952576305"),
                row("E.Leclerc", "EasyImpact Bosch", 49.9, ean="4059952576305"),
                row("E.Leclerc", "Solo", 10, ean="123456789012")]
        duels, wins = price_duels(rows)
        self.assertEqual(len(duels), 2)
        self.assertEqual(duels[0]["moins_cher"], ["Castorama"])
        self.assertAlmostEqual(duels[0]["ecart"], (227.5 - 199.9) / 199.9)
        self.assertEqual(duels[1]["moins_cher"], [])
        self.assertEqual(wins["Castorama"], 1)

    def test_promotions_quartiles_and_bestseller_merge(self):
        rows = [row("Castorama", f"Perceuse {i}", 10 * i, 12 * i if i % 2 else None) for i in range(1, 5)]
        rows += [row("Castorama", "Établi pliant", 30, kind="top", position=2),
                 row("E.Leclerc", "Etabli pliant", kind="top", position=1),
                 row("E.Leclerc", "Visseuse", kind="top", position=3)]
        report = {"semaine": "2026-W51", "couverture": {n: {"etat": "ok"} for n in ENSEIGNES}, "produits": rows,
                  "temps_forts": {"Castorama": ["Spécial idées cadeaux de Noël", "Bien choisir son chauffage"]}}
        data = analyse(report)
        casto = next(i for i in data["enseignes"] if i["enseigne"] == "Castorama")
        self.assertEqual(casto["part_promo"], 2 / 5)
        self.assertEqual(data["rayons"][0]["series"][0]["mediane"], 25)
        self.assertEqual(data["top"][0]["score"], 2)
        self.assertEqual(data["top"][0]["prix"], 30)
        self.assertEqual(data["themes"]["Castorama"]["Noël et cadeaux"], ["Spécial idées cadeaux de Noël"])
        self.assertIn("Chauffage et hiver", theme_of("Nos solutions pour rester au chaud"))

    def test_evolution_detects_price_moves(self):
        before = {"semaine": "2026-W50", "couverture": {}, "produits": [row("Castorama", "Perceuse", 100, ean="1234567890123")]}
        after = {"semaine": "2026-W51", "couverture": {}, "produits": [row("Castorama", "Perceuse", 80, ean="1234567890123"),
                                                                      row("Castorama", "Nouveau", 5, kind="top")]}
        evo = analyse(after, before)["evolution"]
        self.assertEqual(evo["comparables"], 1)
        self.assertAlmostEqual(evo["baisses"][0]["variation"], -0.2)
        self.assertEqual([r["titre"] for r in evo["entrees_top"]], ["Nouveau"])


class SiteTests(unittest.TestCase):
    def write_report(self, reports, week="2026-W51", when=DATE, title="Ponceuse <pro>"):
        coverage = {name: {"etat": "ok", "pages": 1, "pages_prevues": 1, "produits": 0, "erreurs": []} for name in ENSEIGNES}
        coverage["Bricozor"] = {"etat": "indisponible", "pages": 0, "pages_prevues": 1, "produits": 0, "erreurs": ["/ · HTTP 403"]}
        rows = [row("Castorama", title, 99.9, 129.9, ean="1234567890123"), row("E.Leclerc", "Ponceuse", 89.9, ean="1234567890123"),
                row("Castorama", "Visseuse", 49.9, kind="top")]
        report = {"version": VERSION, "semaine": week, "collecte": when.isoformat(), "couverture": coverage,
                  "temps_forts": {"Castorama": ["Nos meilleures ventes"]}, "produits": rows}
        (reports / f"{week}.json").write_text(json.dumps(report), encoding="utf-8")
        return report

    def test_site_pages_exports_and_relative_links(self):
        with tempfile.TemporaryDirectory() as temp:
            reports = Path(temp) / "reports"
            output = Path(temp) / "subpath"
            reports.mkdir()
            self.write_report(reports, "2026-W50", datetime(2026, 12, 7, 8, tzinfo=timezone.utc))
            self.write_report(reports)
            site.build(reports, output)
            home = (output / "index.html").read_text()
            self.assertIn("Ponceuse &lt;pro&gt;", home)
            self.assertIn("Duels de prix", home)
            self.assertIn("E.Leclerc est le moins cher sur le seul produit identique relevé", home)
            self.assertIn('<option value="rapports/2026-W50/index.html">Sem. 50', home)
            self.assertIn("Part de produits en promotion, semaine après semaine", home)
            self.assertIn("Inaccessible", home)
            csv_text = (output / "rapports/2026-W51/produits.csv").read_text(encoding="utf-8")
            self.assertIn("Ponceuse <pro>;", csv_text)
            self.assertIn("Semaine 51", (output / "archives/index.html").read_text())
            self.assertIn("Leroy Merlin est volontairement exclu", (output / "methodologie.html").read_text())
            self.assertIn("Pas de connexion", (output / "offline.html").read_text())
            manifest = json.loads((output / "manifest.webmanifest").read_text())
            self.assertEqual(manifest["display"], "standalone")
            for icon in manifest["icons"]:
                self.assertTrue((output / icon["src"]).exists(), icon)
            worker = (output / "sw.js").read_text()
            shell = json.loads(worker.split("const SHELL = ", 1)[1].split(";\n", 1)[0])
            self.assertIn("rapports/2026-W50/index.html", shell)
            for path in shell:
                self.assertTrue(path == "./" or (output / path).exists(), path)
            week_page = (output / "rapports/2026-W50/index.html").read_text()
            self.assertIn('data-root="../../"', week_page)
            self.assertIn("Semaine 51 →", week_page)
            for document in output.rglob("*.html"):
                parser = Links()
                parser.feed(document.read_text())
                for link in parser.local:
                    self.assertTrue((document.parent / link.split("#")[0]).exists(), (document, link))

    def test_empty_site_and_rejection_of_external_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            reports = Path(temp) / "reports"
            reports.mkdir()
            output = Path(temp) / "site"
            site.build(reports, output)
            self.assertIn("Aucun rapport publié", (output / "index.html").read_text())
            report = self.write_report(reports)
            report["produits"][0]["url"] = "https://example.org/"
            (reports / "2026-W51.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "Produit invalide"):
                site.build(reports, output)


if __name__ == "__main__":
    unittest.main()
