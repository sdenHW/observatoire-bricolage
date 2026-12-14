"""Relève les produits, prix et temps forts affichés dans le HTML public des enseignes."""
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
VERSION = 2
AGENT = "ObservatoireBricolage"
MAX_BYTES = 8_000_000
HEADERS = {
    "User-Agent": f"Mozilla/5.0 (compatible; {AGENT}/2.0; +https://github.com/sdenHW/observatoire-bricolage)",
    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9",
}

# L'ordre des enseignes fixe aussi leur couleur dans les graphiques.
ENSEIGNES = {
    "Castorama": {"domaine": "castorama.fr", "profil": "Grande surface de bricolage", "pages": ("/",)},
    "Brico Dépôt": {"domaine": "bricodepot.fr", "profil": "Discount bricolage", "pages": ("/",)},
    "E.Leclerc": {"domaine": "e.leclerc", "profil": "Hypermarché, rayons bricolage", "pages": ("/",)},
    "Bricozor": {"domaine": "bricozor.com", "profil": "Spécialiste quincaillerie en ligne", "pages": ("/",)},
    "Lidl": {"domaine": "lidl.fr", "profil": "Discount alimentaire, gamme bricolage Parkside", "pages": ("/",)},
    "Action": {"domaine": "action.com", "profil": "Discount non alimentaire", "pages": ("/fr-fr/",)},
}

# Panier de rayons comparés d'une enseigne à l'autre. « mots » garde les produits du
# rayon, « exclus » écarte ceux dont le titre commence par un accessoire (« Pistolet pour nettoyeur… »).
RAYONS = {
    "Perceuses-visseuses": {
        "mots": r"perceuse|visseuse|perforateur|tournevis (?:electrique|sans fil)",
        "exclus": r"foret|meche|embout|batterie seule|chargeur seul|support|adaptateur|mandrin seul|(?:set|jeu|coffret) de tournevis|mallette",
        "Castorama": "/outillage/outillage-electroportatif/perceuse-visseuse-perceuse-a-percussion-et-tournevis-sans-fil/cat_id_3796.cat",
        "E.Leclerc": "/cat/perceuse",
        "Lidl": "/h/outils-sans-fil/h10067531",
    },
    "Radiateurs électriques": {
        "mots": r"radiateur|chauffage|convecteur|panneau rayonnant|seche[ -]serviettes?",
        "exclus": r"boitier|thermostat d ambiance|programmateur|support|robinet|pieds?\b|kit de|purgeur|fil pilote",
        "Castorama": "/chauffage-climatisation-et-ventilation/chauffage-electrique/radiateur-electrique/cat_id_316.cat",
        "E.Leclerc": "/cat/radiateur-electrique",
        "Lidl": "/h/chauffer-refroidir/h10067566",
    },
    "Nettoyeurs haute pression": {
        "mots": r"nettoyeur",
        "exclus": r"pistolet|flexible|buse|lance|accessoire|rallonge|kit|piece|filtre|brosse|detergent|nettoyant|pierre|tuyau|rotabuse|raccord",
        "Castorama": "/jardin-et-terrasse/tondeuse-et-outil-motorise/nettoyeur-haute-pression/cat_id_1725.cat",
        "E.Leclerc": "/cat/nettoyeur-haute-pression",
    },
    "Ampoules LED": {
        "mots": r"ampoule|led|spot",
        "exclus": r"guirlande|ruban|bandeau|projecteur|lampadaire|suspension|applique|plafonnier",
        "Castorama": "/luminaire-et-eclairage/ampoule/ampoule-led-fonctionnelle/cat_id_3356.cat",
        "E.Leclerc": "/cat/ampoule",
        "Action": "/fr-fr/c/bricolage/eclairage/",
    },
    "Boîtes et coffrets à outils": {
        "mots": r"boite|coffret|caisse|malette|mallette|valise|servante|sac a outils|organiseur",
        "exclus": r"bague|foret|embouts? seuls?|(?:coffret|jeu|set) d ?(?:e )?(?:embouts|forets|meches)",
        "Castorama": "/outillage/outillage-a-main/coffret-et-boite-a-outils-complete/cat_id_4283.cat",
        "E.Leclerc": "/cat/boite-a-outils-complete",
        "Lidl": "/h/boites-a-outils-sets-d-outillage/h10018978",
        "Action": "/fr-fr/c/bricolage/outils/",
    },
}

SIGNALS = re.compile(
    r"(?:(?:nos|les|le) )?(?:meilleures? ventes?|top (?:des )?ventes?(?: arrivages)?|"
    r"produits? populaires?|best sellers?|bestsellers?|les plus vendus|les plus populaires)"
    r"(?: du moment| de la semaine)?"
)
GENERIC_HEADINGS = {
    "paiement", "categories", "filtres", "trier", "filtrer", "pagination", "nos engagements",
    "notre engagement", "nos partenaires", "nos catalogues", "acheter en ligne", "information produit",
}
NO_BRAND = {"unbranded", "bats no brand", "sans marque", "generique", "no brand", "autre", "marque distributeur"}
ALIASES = {"karcher": "Kärcher", "black decker": "Black+Decker", "dewalt": "DeWalt", "inf": "INF"}
BRANDS = (
    "AEG", "Atlantic", "Bahco", "Bestherm", "Black+Decker", "Black & Decker", "Bosch", "Carrera", "Chacon",
    "Colours", "Dexter", "DeWalt", "Diall", "Dremel", "Einhell", "Erbauer", "Facom", "Festool", "GoodHome",
    "Hikoki", "Kärcher", "Karcher", "Lavor", "Ledvance", "Mac Allister", "Magnusson", "Makita", "Metabo",
    "Michelin", "Milwaukee", "Nilfisk", "Osram", "Philips", "Ryobi", "Sauter", "Stanley", "Thermor",
    "Titan", "Tolsen", "Wolfcraft", "Worx", "Xanlite", "Blyss", "Fartools", "Silverline", "Sencys", "Grohe",
    "Noirot", "Foxter", "Cooke & Lewis", "Airelec", "Acova", "Supra", "Heller", "Ribimex", "Parkside",
    "Lumos", "Calibor", "Bestherm", "Kalia", "Hyundai", "Scheppach", "Ferm", "Varo", "Valex", "Vitrex",
    "Werckmann", "Brüder Mannesmann", "Keter", "LSC", "Grundig", "Bison", "Livarno", "Tronic", "Qbrick",
)
LIMIT_TOP = 25
PRICE = re.compile(r"(\d{1,3}(?:[\s  .]?\d{3})*|\d+)\s*(?:[,.]\s*(\d{2}))?\s*€")


def normalize(value):
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", ascii_text))


def clean(value):
    return " ".join((value or "").split())


def to_price(text):
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return round(float(text), 2) if text > 0 else None
    match = PRICE.search(text.replace(" ", " "))
    if not match:
        return None
    whole = re.sub(r"[\s .]", "", match.group(1))
    value = float(f"{whole}.{match.group(2) or '00'}")
    return value if 0 < value < 100_000 else None


def ean_of(value):
    value = (value or "").strip()
    return value if re.fullmatch(r"\d{8}|\d{12,14}", value) else None


def brand_in(title):
    folded = normalize(title)
    for brand in BRANDS:
        if re.search(rf"\b{re.escape(normalize(brand))}\b", folded):
            return "Kärcher" if brand == "Karcher" else "Black+Decker" if brand == "Black & Decker" else brand
    return None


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
    """Client poli : robots.txt, délai entre requêtes, domaine unique, taille bornée."""

    def __init__(self, domain):
        self.domain = domain
        self.opener = build_opener(NoRedirect())
        self.robots = {}
        self.last_request = 0.0

    def request(self, url, delay=1.5):
        for attempt in range(2):
            time.sleep(max(0, delay - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                with self.opener.open(Request(url, headers=HEADERS), timeout=20) as response:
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
                raise ValueError("robots.txt illisible (protection anti-robot probable)")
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
            delay = max(policy.crawl_delay(AGENT) or 0, 1.5)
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
    return clean(" ".join(element.xpath(
        ".//text()[not(ancestor::script or ancestor::style or ancestor::template or ancestor::*[@hidden])]"
    )))


def record(enseigne, page, liste, kind, position, **fields):
    row = {
        "enseigne": enseigne, "type": kind, "liste": liste, "rayon": None, "position": position,
        "titre": None, "marque": None, "ean": None, "prix": None, "prix_barre": None,
        "note": None, "avis": None, "vendeur": None, "badges": [], "url": None, "page": page,
    }
    row.update(fields)
    row["titre"] = clean(row["titre"])
    if row["marque"] and normalize(row["marque"]) in NO_BRAND:
        row["marque"] = None
    if not row["marque"]:
        row["marque"] = brand_in(row["titre"])
    if row["marque"]:
        key = normalize(row["marque"])
        row["marque"] = ALIASES.get(key) or (row["marque"].title() if row["marque"].isupper() and len(row["marque"]) > 4 else row["marque"])
    if row["prix_barre"] is not None and (row["prix"] is None or row["prix_barre"] <= row["prix"]):
        row["prix_barre"] = None
    return row


def valid(row, domain):
    return (4 <= len(row["titre"]) <= 300 and "€" not in row["titre"]
            and source_url(row["url"], domain) is not None)


def headings(document):
    seen, output = set(), []
    for element in document.xpath("//main//h2 | //main//h3[contains(@class,'title')] | //body//h2"):
        if element.xpath("ancestor::*[@hidden] | ancestor::footer | ancestor::nav | ancestor::header"):
            continue
        text = visible_text(element)
        key = normalize(text)
        if not 4 <= len(text) <= 90 or key in seen or key in GENERIC_HEADINGS or "€" in text:
            continue
        if element.xpath("ancestor::*[@data-testid='product' or @data-product-card or contains(@class,'product-wrapped-link')]"):
            continue
        seen.add(key)
        output.append(text)
    return output[:18]


# --- Castorama ---------------------------------------------------------------

def castorama_card(card, page, enseigne, liste, kind, position):
    link = card.xpath(".//a[@data-testid='product-link']/@href")
    title = card.xpath(".//*[@data-testid='product-name']")
    if not link or not title:
        return None
    rating = re.search(r"(\d+(?:[.,]\d+)?) étoiles? sur 5 à partir de (\d+)",
                       " ".join(card.xpath(".//*[contains(@class,'sr-only')]/text()")))
    seller = re.sub(r"^Vendu et expédié par\s*", "", visible_text(card.xpath(".//*[@data-testid='seller-info']")[0])) \
        if card.xpath(".//*[@data-testid='seller-info']") else None
    prices = card.xpath(".//*[@data-testid='product-price']")
    was = card.xpath(".//*[@data-testid='was-price']")
    url = urlsplit(urljoin(page, link[0]))._replace(query="").geturl()
    return record(
        enseigne, page, liste, kind, position, titre=visible_text(title[0]), url=url,
        ean=ean_of(card.get("data-ean")), prix=to_price(visible_text(prices[0])) if prices else None,
        prix_barre=to_price(visible_text(was[0])) if was else None,
        note=float(rating.group(1).replace(",", ".")) if rating else None,
        avis=int(rating.group(2)) if rating else None, vendeur=seller,
        badges=sorted({visible_text(x).rstrip("*").strip() for x in card.xpath(".//*[@data-testid='roundel']") if visible_text(x)}),
    )


def parse_castorama(document, page, enseigne, rayon=None):
    rows = []
    if rayon:
        for card in document.xpath("//main//*[@data-testid='product'] | //*[@data-testid='product'][not(ancestor::main)]"):
            if card.xpath("ancestor::*[@data-testid='tile-carousel-wrapper']"):
                continue
            row = castorama_card(card, page, enseigne, rayon, "rayon", len(rows) + 1)
            if row:
                row["rayon"] = rayon
                rows.append(row)
        return rows
    for wrapper in document.xpath("//*[@data-testid='tile-carousel-wrapper']"):
        title = wrapper.xpath(".//h2")
        label = visible_text(title[0]) if title else "Sélection"
        kind = "top" if SIGNALS.fullmatch(normalize(label)) else "accueil"
        cards = wrapper.xpath(".//*[@data-testid='product']")
        for position, card in enumerate(cards, 1):
            row = castorama_card(card, page, enseigne, label, kind, position)
            if row:
                rows.append(row)
    return rows


# --- Brico Dépôt (données Nuxt embarquées) ------------------------------------

def nuxt_payload(document):
    scripts = document.xpath("//script[@id='__NUXT_DATA__']/text()")
    if not scripts:
        return None
    table = json.loads(scripts[0])
    wrappers = {"Reactive", "ShallowReactive", "Ref", "ShallowRef"}

    def resolve(index, depth=0):
        if depth > 60 or not isinstance(index, int) or not 0 <= index < len(table):
            return None
        value = table[index]
        if isinstance(value, list):
            if value and isinstance(value[0], str) and value[0] in wrappers:
                return resolve(value[1], depth + 1) if len(value) > 1 else None
            if value and isinstance(value[0], str) and value[0] in {"Set", "Map", "Date", "EmptyRef", "EmptyShallowRef"}:
                return None
            return [resolve(item, depth + 1) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item, depth + 1) for key, item in value.items()}
        return value
    return resolve(0)


def parse_bricodepot(document, page, enseigne, rayon=None):
    payload = nuxt_payload(document)
    if payload is None:
        return []
    sliders = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and key.startswith("productSlider-") and isinstance(value, list):
                    sliders.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(payload)

    rows = []
    for products in sliders:
        products = [item for item in products if isinstance(item, dict) and item.get("url_path_full")]
        if not products:
            continue
        first = products[0]["url_path_full"]
        anchor = document.xpath(f"//a[contains(@href, '{first.split('/')[2]}')]") if first.count("/") >= 2 else []
        label = "Sélection page d'accueil"
        if anchor:
            heading = anchor[0].xpath("preceding::h2[1]")
            if heading:
                label = visible_text(heading[0]) or label
        kind = "top" if SIGNALS.fullmatch(normalize(label)) else "accueil"
        for position, item in enumerate(products, 1):
            price = (item.get("price_range") or {}).get("minimum_price_including_tax") or {}
            final = (price.get("final_price") or {}).get("value")
            regular = (price.get("regular_price") or {}).get("value")
            brands = [entry.get("name") for entry in item.get("brand_name") or [] if isinstance(entry, dict)]
            labels = [entry.get("title") for entry in item.get("labels") or [] if isinstance(entry, dict) and entry.get("title")]
            rows.append(record(
                enseigne, page, label, kind, position, titre=item.get("name"),
                url=urljoin(page, item["url_path_full"]), ean=ean_of(item.get("ean_code") or item.get("sku")),
                prix=to_price(final), prix_barre=to_price(regular), marque=brands[0] if brands else None,
                badges=sorted(set(labels)), vendeur="Brico Dépôt",
            ))
    return rows


# --- E.Leclerc ----------------------------------------------------------------

def parse_leclerc(document, page, enseigne, rayon=None):
    rows = []
    if not rayon:
        return rows  # La page d'accueil est généraliste : seuls ses temps forts sont retenus.
    for card in document.xpath("//article[@data-product-card]"):
        link = card.xpath(".//h3//a[@href]")
        if not link:
            continue
        slot = visible_text(card.xpath(".//*[@slot='price-striked-content']")[0]) if card.xpath(".//*[@slot='price-striked-content']") else ""
        text = visible_text(card)
        striked = re.search(r"Prix barré ([\d\s,.]+€), nouveau prix ([\d\s,.]+€)", slot)
        if striked:
            current, before = to_price(striked.group(2)), to_price(striked.group(1))
        else:
            current, before = to_price(slot), None
        rating = re.search(r"évaluation de (\d+(?:\.\d+)?) sur 5, (\d+) avis", text)
        seller = re.search(r"Vendu par\s+(.+?)(?:\s+Autres? offres?|\s+Le produit a|\s+Vérifier|$)", text)
        brand = link[0].xpath("ancestor::h3[1]/following-sibling::p[1]")
        badges = [label for label in ("BON PLAN", "NOUVEAUTÉ", "EXCLU WEB", "PRIX CHOC") if label in text]
        rows.append(record(
            enseigne, page, rayon or "Sélection page d'accueil", "rayon" if rayon else "accueil", len(rows) + 1,
            titre=link[0].get("title") or visible_text(link[0]), url=urljoin(page, link[0].get("href")),
            ean=ean_of(card.get("data-ean")), prix=current, prix_barre=before,
            marque=visible_text(brand[0]) if brand else None,
            note=float(rating.group(1)) if rating else None, avis=int(rating.group(2)) if rating else None,
            vendeur=seller.group(1).strip() if seller else None, badges=badges, rayon=rayon,
        ))
    return rows


# --- Bricozor -------------------------------------------------------------------

def parse_bricozor(document, page, enseigne, rayon=None):
    rows, counters = [], {}
    for card in document.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' product-wrapped-link ')]"):
        title = card.xpath(".//span[@class='title']")
        heading = card.xpath("preceding::h2[not(ancestor::*[contains(@class,'product-wrapped-link')])][1]")
        label = visible_text(heading[0]) if heading else "Sélection page d'accueil"
        if not title:
            continue
        counters[label] = counters.get(label, 0) + 1
        price = card.xpath(".//*[contains(@class,'price-primary-js')]")
        brand = card.xpath(".//span[@class='brand']")
        rows.append(record(
            enseigne, page, label, "top" if SIGNALS.fullmatch(normalize(label)) else "accueil", counters[label],
            titre=visible_text(title[0]), url=card.get("data-href"),
            prix=to_price(visible_text(price[0])) if price else None,
            marque=visible_text(brand[0]).title() if brand else None, vendeur="Bricozor",
            badges=["À partir de"] if card.xpath(".//*[contains(@class,'price-from-statement')]") else [],
        ))
    return rows


# --- Lidl : données JSON de chaque vignette (data-grid-data) ----------------------

def parse_lidl(document, page, enseigne, rayon=None):
    rows = []
    if not rayon:
        return rows  # Accueil généraliste (alimentaire) : seuls ses temps forts sont retenus.
    for node in document.xpath("//*[@data-grid-data]"):
        try:
            item = json.loads(node.get("data-grid-data"))
        except ValueError:
            continue
        price = item.get("price") or {}
        brand = item.get("brand") or {}
        path = item.get("canonicalUrl") or item.get("canonicalPath")
        if not item.get("havingPrice", True) or not path:
            continue
        rows.append(record(
            enseigne, page, rayon, "rayon", len(rows) + 1,
            titre=html.fromstring(item.get("title") or item.get("fullTitle") or "-").text_content(), url=urljoin(page, path),
            prix=float(price["price"]) if isinstance(price.get("price"), (int, float)) else None,
            prix_barre=float(price["oldPrice"]) if isinstance(price.get("oldPrice"), (int, float)) else None,
            marque=re.sub(r"[®™]", "", brand.get("name") or "").strip() or None, vendeur="Lidl", rayon=rayon,
            badges=["Offre du jour"] if item.get("dealOfDay") else [],
        ))
    return rows


# --- Action : vignettes produit (data-testid) ---------------------------------------

def parse_action(document, page, enseigne, rayon=None):
    rows = []
    if not rayon:
        return rows  # Accueil généraliste : seuls ses temps forts sont retenus.
    for card in document.xpath("//*[@data-testid='product-card']"):
        link = card.xpath(".//a[@data-testid='product-card-link']/@href")
        title = card.xpath(".//*[@data-testid='product-card-title']")
        whole = card.xpath("string(.//*[@data-testid='product-card-price-whole'])").strip()
        cents = card.xpath("string(.//*[@data-testid='product-card-price-fractional'])").strip() or "00"
        if not link or not title or not whole.isdigit():
            continue
        description = card.xpath(".//*[@data-testid='product-card-description']")
        image = " ".join(card.xpath(".//img[@data-testid='product-card-image']/@srcset"))
        ean = re.search(r"/\d+_(\d{13})-", image)
        reviews = re.search(r"\((\d+)\)", card.xpath("string(.//*[@data-testid='product-card-rating'])"))
        name = visible_text(title[0]) + (" " + visible_text(description[0]) if description else "")
        rows.append(record(
            enseigne, page, rayon, "rayon", len(rows) + 1, titre=name, url=urljoin(page, link[0]),
            ean=ean_of(ean.group(1)) if ean else None, prix=float(f"{int(whole)}.{cents[:2]:0<2}"),
            avis=int(reviews.group(1)) if reviews else None, vendeur="Action", rayon=rayon,
        ))
    return rows


PARSERS = {
    "Castorama": parse_castorama, "Brico Dépôt": parse_bricodepot, "E.Leclerc": parse_leclerc,
    "Bricozor": parse_bricozor, "Lidl": parse_lidl, "Action": parse_action,
}


def page_rows(markup, page, enseigne, rayon=None):
    document = html.fromstring(markup)
    parser = PARSERS[enseigne]
    rows = parser(document, page, enseigne, rayon)
    domain = ENSEIGNES[enseigne]["domaine"]
    unique, seen = [], set()
    for row in rows:
        key = (row["liste"], row["url"])
        if valid(row, domain) and key not in seen:
            seen.add(key)
            unique.append(row)
    return unique, ([] if rayon else headings(document))


def scrape(enseigne):
    config = ENSEIGNES[enseigne]
    client = PublicPages(config["domaine"])
    host = "www." + config["domaine"]
    targets = [(path, None) for path in config["pages"]]
    targets += [(paths[enseigne], rayon) for rayon, paths in RAYONS.items() if enseigne in paths]
    rows, themes, errors, checked = [], [], [], 0
    for path, rayon in targets:
        try:
            markup, page = client.get(f"https://{host}{path}")
            found, titles = page_rows(markup, page, enseigne, rayon)
            if rayon:
                words = re.compile(rf"\b(?:{RAYONS[rayon]['mots']})", re.I)
                banned = re.compile(rf"^(?:lot de |kit de )?(?:{RAYONS[rayon]['exclus']})", re.I)
                found = [row for row in found if words.search(normalize(row["titre"]))
                         and not banned.search(normalize(row["titre"]))]
                for position, row in enumerate(found, 1):
                    row["position"] = position
            rows.extend(found)
            if rayon and not found:
                errors.append(f"{path} · aucun produit lisible")
            themes.extend(title for title in titles if title not in themes)
            checked += 1
        except (URLError, TimeoutError, http.client.HTTPException, ValueError, etree.ParserError) as error:
            reason = f"HTTP {error.code}" if isinstance(error, HTTPError) else str(getattr(error, "reason", error))
            errors.append(f"{path} · {reason}")
            print(f"{enseigne} · {path} · {reason}")
            if isinstance(error, HTTPError) and error.code in {403, 429}:
                break
            if isinstance(error, ValueError) and "robots" in str(error) and checked == 0:
                break
    state = "ok" if checked == len(targets) else "partiel" if checked else "indisponible"
    status = {"etat": state, "pages": checked, "pages_prevues": len(targets),
              "produits": len({row["url"] for row in rows}), "erreurs": errors[:5]}
    return status, rows, themes[:18]


def week_id(observed_at):
    iso = observed_at.astimezone(PARIS).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def scheduled_slot(observed_at, cron):
    """Sélectionne le créneau UTC correspondant à 9 h à Paris cette semaine."""
    local = observed_at.astimezone(PARIS)
    scheduled = local.replace(hour=9, minute=0, second=0, microsecond=0)
    return cron == f"0 {9 - int(scheduled.utcoffset().total_seconds() // 3600)} * * 1"


def write_report(report, directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (report["semaine"] + ".json")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def collect(observed_at, directory, enseignes=None):
    names = list(enseignes or ENSEIGNES)
    with ThreadPoolExecutor(max_workers=len(names)) as executor:
        batches = dict(zip(names, executor.map(scrape, names)))
    coverage = {name: batches[name][0] for name in names}
    if all(status["etat"] == "indisponible" for status in coverage.values()):
        raise RuntimeError("Aucune enseigne accessible. Le dernier rapport reste publié.")
    report = {
        "version": VERSION,
        "semaine": week_id(observed_at),
        "collecte": observed_at.astimezone(PARIS).isoformat(timespec="seconds"),
        "couverture": coverage,
        "temps_forts": {name: batches[name][2] for name in names if batches[name][2]},
        "produits": [row for name in names for row in batches[name][1]],
    }
    return write_report(report, directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled-slot", metavar="CRON", help="Vérifie le créneau sans lancer de collecte.")
    parser.add_argument("--rapports", type=Path, default=ROOT / "rapports")
    parser.add_argument("--enseigne", action="append", choices=list(ENSEIGNES), help="Limite la collecte.")
    args = parser.parse_args()
    now = datetime.now(PARIS)
    if args.scheduled_slot is not None:
        print(str(scheduled_slot(now, args.scheduled_slot)).lower())
        return
    try:
        print(collect(now, args.rapports, args.enseigne))
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
