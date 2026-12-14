"""Relève les libellés de popularité dans le HTML public des enseignes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import http.client
import json
from pathlib import Path
import re
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from lxml import etree, html
from protego import Protego

ROOT = Path(__file__).resolve().parents[1]
PARIS = ZoneInfo("Europe/Paris")
ENSEIGNES = {
    "Castorama": "castorama.fr",
    "Brico Dépôt": "bricodepot.fr",
    "Bricomarché": "bricomarche.com",
    "Mr.Bricolage": "mr-bricolage.fr",
    "ManoMano": "manomano.fr",
}
PAGES = {
    "Castorama": ("/", "/bonnes-affaires/toutes-les-offres-outillage/cat_id_0010212.cat"),
    "Brico Dépôt": ("/", "/produits/outillage"),
    "Bricomarché": ("/", "/c/outillage/em10"),
    "Mr.Bricolage": ("/", "/outillage-u.html"),
    "ManoMano": ("/", "/bs"),
}
PRODUCT_PATHS = {
    "Castorama": re.compile(r"/[^/]+/[^/]+\.prd$"),
    "Brico Dépôt": re.compile(r"/p/\d+/[^/]+/?$"),
    "Bricomarché": re.compile(r"/p/[^/]+/\d+/?$"),
    "Mr.Bricolage": re.compile(r"/[^/]+\.html$"),
    "ManoMano": re.compile(r"/p/[^/]+/?$"),
}
SIGNALS = re.compile(
    r"(?:(?:nos|les) )?(?:meilleures? ventes?|top ventes?(?: arrivages)?|"
    r"produits? populaires?|best sellers?|bestsellers?|les plus vendus|les plus populaires)"
    r"(?: du moment| de la semaine)?"
)
LIMIT = 20
AGENT = "ObservatoireBricolage"
MAX_BYTES = 5_000_000
HEADERS = {
    "User-Agent": f"Mozilla/5.0 (compatible; {AGENT}/1.0; +https://github.com/sdenHW/observatoire-bricolage)",
    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9",
}


def normalize(value):
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", ascii_text))


def source_url(value, domain):
    if not isinstance(value, str) or any(char.isspace() or char == "\\" for char in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.netloc.lower() not in {domain, f"www.{domain}"}:
            return None
        return parts._replace(netloc=parts.netloc.lower(), path=parts.path or "/", fragment="").geturl()
    except ValueError:
        return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicPages:
    def __init__(self, domain):
        self.domain = domain
        self.opener = build_opener(NoRedirect())
        self.robots = {}
        self.last_request = 0.0

    def request(self, url, delay=1.0):
        for attempt in range(2):
            time.sleep(max(0, delay - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                with self.opener.open(Request(url, headers=HEADERS), timeout=15) as response:
                    data = response.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("taille maximale dépassée")
                    return data.decode(response.headers.get_content_charset() or "utf-8", "replace")
            except HTTPError as error:
                if attempt or error.code not in {500, 502, 503, 504}:
                    raise
            except (URLError, TimeoutError, http.client.HTTPException):
                if attempt:
                    raise

    def policy(self, origin):
        if origin not in self.robots:
            try:
                robots = self.request(origin + "/robots.txt")
            except HTTPError as error:
                if error.code not in {404, 410}:
                    raise
                robots = ""
            if robots.lstrip().startswith("<"):
                raise ValueError("robots.txt illisible")
            self.robots[origin] = Protego.parse(robots)
        return self.robots[origin]

    def get(self, url):
        for _ in range(4):
            url = source_url(url, self.domain)
            if not url:
                raise ValueError("adresse en dehors du domaine surveillé")
            origin = "https://" + urlsplit(url).netloc
            policy = self.policy(origin)
            if not policy.can_fetch(url, AGENT):
                raise ValueError("page exclue par robots.txt")
            delay = max(policy.crawl_delay(AGENT) or 0, 1)
            if delay > 15:
                raise ValueError("délai robots.txt incompatible avec la collecte")
            try:
                return self.request(url, delay), url
            except HTTPError as error:
                location = error.headers.get("Location")
                if error.code not in {301, 302, 303, 307, 308} or not location:
                    raise
                url = urljoin(url, location)
        raise ValueError("trop de redirections")


def visible_text(element):
    return " ".join(" ".join(element.xpath(
        ".//text()[not(ancestor::script or ancestor::style or ancestor::template or ancestor::*[@hidden])]"
    )).split())


def get_product(anchor, page, enseigne):
    href = anchor.get("href")
    url = source_url(urljoin(page, href), ENSEIGNES[enseigne])
    if not url or not PRODUCT_PATHS[enseigne].fullmatch(urlsplit(url).path):
        return None
    if enseigne == "Mr.Bricolage" and "product-item-link" not in anchor.get("class", "").split():
        return None
    titles = anchor.xpath(".//h3 | .//*[@itemprop='name']")
    images = anchor.xpath(".//img[@data-testid='image']/@alt")
    heading = visible_text(titles[0]) if titles else ""
    if not heading and images:
        heading = images[0]
    if not heading:
        heading = anchor.get("aria-label") or anchor.get("title") or visible_text(anchor)
    heading = re.sub(r"^(?:voir le produit|en savoir plus sur)\s+", "", heading, flags=re.I)
    heading = " ".join(heading.split())
    if not 4 <= len(heading) <= 300 or normalize(heading) in {"", "voir le produit", "voir l article"}:
        return None
    if "€" in heading:
        return None
    if enseigne != "ManoMano":
        url = urlsplit(url)._replace(query="").geturl()
    return heading, url


def listed_products(block, label, page, enseigne):
    found = {}
    anchors = block.xpath(".//a[@href and not(ancestor::*[@hidden])]")
    for anchor in anchors:
        product = get_product(anchor, page, enseigne)
        if product:
            title, url = product
            found.setdefault(url, {
                "enseigne": enseigne, "titre": title, "produit_url": url, "url": page,
                "signal": label, "position": len(found) + 1,
            })
    return list(found.values())


def page_observations(markup, page, enseigne):
    document = html.fromstring(markup)
    if not document.xpath("//main | //*[@role='main']"):
        raise ValueError("contenu principal absent du HTML")
    output = []
    for heading in document.xpath("//main//*[self::h1 or self::h2 or self::h3 or self::h4][not(ancestor::*[@hidden])]"):
        signal = visible_text(heading)
        if not SIGNALS.fullmatch(normalize(signal)):
            continue
        if enseigne == "ManoMano" and urlsplit(page).path.rstrip("/") == "/bs":
            for block in document.xpath("//main//*[@data-testid='best-sellers']"):
                category = normalize(visible_text(block[0][0])) if len(block) and len(block[0]) else ""
                if category in {"animalerie", "electromenager", "mobilier d interieur"}:
                    continue
                output.extend(listed_products(block, signal, page, enseigne))
            break
        if enseigne == "Castorama":
            blocks = heading.xpath("ancestor::*[@data-testid='tile-carousel-wrapper'][1]")
        else:
            blocks = heading.xpath("ancestor::section[1]")
        if blocks:
            output.extend(listed_products(blocks[0], signal, page, enseigne))

    if enseigne == "Brico Dépôt":
        for tab in document.xpath("//button[@aria-selected='true'][not(ancestor::*[@hidden])]"):
            signal = visible_text(tab)
            if not SIGNALS.fullmatch(normalize(signal)):
                continue
            sliders = tab.xpath("ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' product-slider-viewport ')][1]")
            if sliders:
                for block in sliders[0].xpath("following-sibling::div[1]"):
                    output.extend(listed_products(block, signal, page, enseigne))
    return output


def scrape(enseigne):
    domain = ENSEIGNES[enseigne]
    client = PublicPages(domain)
    observations = []
    checked = 0
    for path in PAGES[enseigne]:
        try:
            markup, page = client.get(f"https://www.{domain}{path}")
            observations.extend(page_observations(markup, page, enseigne))
            checked += 1
        except (URLError, TimeoutError, http.client.HTTPException, ValueError, etree.ParserError) as error:
            print(f"{enseigne} · {path} · {error}")
            if isinstance(error, HTTPError) and error.code in {403, 429}:
                break
    state = "ok" if checked == len(PAGES[enseigne]) else "partiel" if checked else "indisponible"
    return {"etat": state, "pages": checked, "signaux": len({item["produit_url"] for item in observations})}, observations


def ranking(observations):
    groups = {}
    for item in sorted(observations, key=lambda row: (row["position"], row["url"], row["produit_url"])):
        group = groups.setdefault(normalize(item["titre"]), {})
        group.setdefault(item["enseigne"], item)
    rows = []
    for group in groups.values():
        evidence = [group[name] for name in ENSEIGNES if name in group]
        rows.append({"produit": next(iter(group.values()))["titre"],
                     "score": len(evidence), "sources": evidence})
    return sorted(rows, key=lambda row: (
        -row["score"], min(source["position"] for source in row["sources"]), normalize(row["produit"]),
    ))[:LIMIT]


def week_id(observed_at):
    iso = observed_at.astimezone(PARIS).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def scheduled_slot(observed_at, cron):
    """Sélectionne le créneau UTC correspondant à 9 h à Paris cette semaine."""
    local = observed_at.astimezone(PARIS)
    scheduled = local.replace(hour=9, minute=0, second=0, microsecond=0)
    return cron == f"0 {9 - int(scheduled.utcoffset().total_seconds() // 3600)} * * 1"


def collect(observed_at, directory):
    with ThreadPoolExecutor(max_workers=len(ENSEIGNES)) as executor:
        batches = list(executor.map(scrape, ENSEIGNES))
    coverage = dict(zip(ENSEIGNES, (status for status, _ in batches)))
    if all(status["etat"] == "indisponible" for status in coverage.values()):
        raise RuntimeError("Aucune enseigne accessible. Le dernier rapport reste publié.")
    report = {
        "semaine": week_id(observed_at),
        "collecte": observed_at.astimezone(PARIS).isoformat(timespec="seconds"),
        "couverture": coverage,
        "classement": ranking([item for _, batch in batches for item in batch]),
    }
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (report["semaine"] + ".json")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled-slot", metavar="CRON", help="Vérifie le créneau sans lancer de collecte.")
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    args = parser.parse_args()
    now = datetime.now(PARIS)
    if args.scheduled_slot is not None:
        print(str(scheduled_slot(now, args.scheduled_slot)).lower())
        return
    try:
        print(collect(now, args.rapports))
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
