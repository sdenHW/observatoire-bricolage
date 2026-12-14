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
from veille import ENSEIGNES, PublicPages, collect, page_observations, ranking, scheduled_slot, week_id

CASTO = "https://www.castorama.fr/"
MANO = "https://www.manomano.fr/bs"
DATE = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)


def observation(enseigne, title, position=1):
    page = f"https://www.{ENSEIGNES[enseigne]}/"
    return {
        "enseigne": enseigne, "titre": title, "position": position,
        "url": page, "produit_url": page + "fiche", "signal": "Meilleures ventes",
    }


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.local = []

    def handle_starttag(self, tag, attrs):
        self.local.extend(value for key, value in attrs if key == "href" and value
                          and not value.startswith(("https://", "#")))


class ScraperTests(unittest.TestCase):
    def test_extracts_only_product_links_inside_popularity_carousel(self):
        markup = """
        <main>
          <div data-testid="tile-carousel-wrapper">
            <h2>Nos meilleures ventes</h2>
            <a href="/ponceuse/123_CAFR.prd"><h3>Ponceuse excentrique</h3></a>
            <a href="/ponceuse/123_CAFR.prd" aria-label="Voir le produit Ponceuse excentrique"></a>
            <a href="https://example.com/produit/25_CAFR.prd"><h3>Autre enseigne</h3></a>
            <a hidden href="/cache/24_CAFR.prd"><h3>Produit caché</h3></a>
          </div>
          <div data-testid="tile-carousel-wrapper">
            <h2>Nos promotions</h2>
            <a href="/visseuse/456_CAFR.prd"><h3>Visseuse</h3></a>
          </div>
        </main>
        """
        rows = page_observations(markup, CASTO, "Castorama")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["titre"], "Ponceuse excentrique")
        self.assertEqual(rows[0]["url"], CASTO)
        self.assertEqual(rows[0]["position"], 1)

    def test_separates_mano_categories_and_requires_the_visible_heading(self):
        markup = """
        <main><h2>Nos top ventes</h2>
          <div data-testid="best-sellers"><div><div>Outillage</div></div>
            <a href="/p/foret-123?model_id=13"><img data-testid="image" alt="Foret"></a>
          </div>
          <div data-testid="best-sellers"><div><div>Animalerie</div></div>
            <a href="/p/gamelle-321"><img data-testid="image" alt="Gamelle"></a>
          </div>
        </main>
        """
        rows = page_observations(markup, MANO, "ManoMano")
        self.assertEqual([row["titre"] for row in rows], ["Foret"])
        self.assertTrue(rows[0]["produit_url"].endswith("?model_id=13"))
        self.assertFalse(page_observations(markup.replace("Nos top ventes", "Promotions"), MANO, "ManoMano"))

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

    def test_score_counts_distinct_sources_and_uses_position_for_ties(self):
        rows = [
            observation("Castorama", "Établi pliant", 3),
            observation("Castorama", "Etabli pliant", 4),
            observation("Bricomarché", "Etabli pliant", 2),
            observation("Castorama", "Agrafeuse", 2),
            observation("ManoMano", "Visseuse"),
        ]
        rows += [observation("Castorama", f"Produit {index}", 10) for index in range(25)]
        result = ranking(rows)
        self.assertEqual(len(result), 20)
        self.assertEqual([item["produit"] for item in result[:3]], ["Etabli pliant", "Visseuse", "Agrafeuse"])
        self.assertEqual([item["score"] for item in result[:3]], [2, 1, 1])

    def test_all_unavailable_keeps_existing_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "2026-W51.json"
            path.write_text("{}")
            with patch("veille.scrape", return_value=({"etat": "indisponible"}, [])):
                with self.assertRaisesRegex(RuntimeError, "Aucune enseigne"):
                    collect(DATE, path.parent)
            self.assertEqual(path.read_text(), "{}")

    def test_iso_week_and_paris_schedule_in_winter_and_summer(self):
        summer = datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc)
        self.assertEqual(week_id(datetime(2021, 1, 1, tzinfo=timezone.utc)), "2020-W53")
        self.assertTrue(scheduled_slot(DATE, "0 8 * * 1"))
        self.assertFalse(scheduled_slot(DATE, "0 7 * * 1"))
        self.assertTrue(scheduled_slot(summer, "0 7 * * 1"))
        self.assertFalse(scheduled_slot(summer, "0 8 * * 1"))


class SiteTests(unittest.TestCase):
    def write_report(self, reports, title="Ponceuse <pro>"):
        coverage = {name: {"etat": "ok", "pages": 2, "signaux": 0} for name in ENSEIGNES}
        coverage["Castorama"]["signaux"] = 1
        report = {"semaine": "2026-W51", "collecte": DATE.isoformat(),
                  "couverture": coverage, "classement": ranking([observation("Castorama", title)])}
        (reports / "2026-W51.json").write_text(json.dumps(report), encoding="utf-8")
        return report

    def test_home_archive_and_standalone_infographic_work_at_relative_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            reports = Path(temp) / "reports"
            output = Path(temp) / "subpath"
            reports.mkdir()
            self.write_report(reports)
            site.build(reports, output)
            home = (output / "index.html").read_text()
            self.assertIn("Ponceuse &lt;pro&gt;", home)
            self.assertIn("À retenir", home)
            self.assertIn('<details class="product-details">', home)
            self.assertIn("Semaine 51", (output / "archives/index.html").read_text())
            infographie = output / "rapports/2026-W51/infographie.html"
            graphic = infographie.read_text()
            self.assertIn('<meter min="0" max="1" value="1"', graphic)
            self.assertIn('aria-label="Castorama : 1 produit sur 1"', graphic)
            self.assertIn('<details class="product-details" open>', graphic)
            self.assertIn("Chaque produit de cette édition", graphic)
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
            self.assertIn("Aucun produit classé", (output / "index.html").read_text())
            report = self.write_report(reports)
            report["classement"][0]["sources"][0]["url"] = "https://example.org/"
            (reports / "2026-W51.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "Sources invalides"):
                site.build(reports, output)


if __name__ == "__main__":
    unittest.main()
