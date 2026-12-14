"""Calcule les indicateurs de la veille à partir d'un rapport (et du précédent)."""
from collections import Counter, defaultdict
from statistics import median

from veille import ENSEIGNES, RAYONS, normalize

THEMES = {
    "Noël et cadeaux": ("noel", "cadeau", "fetes", "black friday", "calendrier"),
    "Chauffage et hiver": ("chauff", "chaud", "hiver", "radiateur", "poele", "isolation", "energie", "froid"),
    "Prix et promotions": ("offre", "promo", "bon plan", "bonnes affaires", "prix", "remise", "solde", "exceptionnel", "arrivage", "economi"),
    "Projets et rénovation": ("renov", "projet", "salle de bain", "cuisine", "terrasse", "fenetre", "cloison", "carrelage", "poser", "installer", "monter", "creez"),
    "Conseils et services": ("conseil", "guide", "accompagne", "service", "choisir", "tuto", "pro ", "pros", "equipe"),
    "Fidélité": ("fidelite", "carte", "club", "avantage"),
    "Nouveautés et sélections": ("nouveau", "nouveaute", "selection", "incontournable", "tendance", "moment", "top des ventes", "meilleures ventes", "ne pas manquer"),
    "Jardin et extérieur": ("jardin", "exterieur", "piscine", "barbecue", "tondeuse"),
}


def quantile(values, q):
    values = sorted(values)
    if not values:
        return None
    position = (len(values) - 1) * q
    low, high = int(position), min(int(position) + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def discount(row):
    if row.get("prix") and row.get("prix_barre"):
        return round(100 * (row["prix_barre"] - row["prix"]) / row["prix_barre"], 1)
    return None


def theme_of(heading):
    folded = f" {normalize(heading)} "
    return [name for name, words in THEMES.items() if any(word in folded for word in words)]


def unique_products(rows):
    """Une ligne par (enseigne, produit) : la première occurrence l'emporte."""
    seen, output = set(), []
    for row in rows:
        key = (row["enseigne"], row.get("ean") or row["url"])
        if key not in seen:
            seen.add(key)
            output.append(row)
    return output


def retailer_stats(name, rows, coverage):
    priced = [row for row in rows if row.get("prix")]
    promos = [row for row in priced if row.get("prix_barre")]
    rated = [row for row in rows if row.get("note") and row.get("avis")]
    third = [row for row in rows if row.get("vendeur") and normalize(row["vendeur"]) != normalize(name)
             and normalize(row["vendeur"]) not in {"e leclerc", "brico depot"}]
    sellers = [row for row in rows if row.get("vendeur")]
    brands = Counter(row["marque"] for row in rows if row.get("marque"))
    reviews = sum(row["avis"] for row in rated)
    return {
        "enseigne": name,
        "profil": ENSEIGNES[name]["profil"],
        "etat": coverage.get("etat", "indisponible"),
        "pages": coverage.get("pages", 0),
        "pages_prevues": coverage.get("pages_prevues", 0),
        "erreurs": coverage.get("erreurs", []),
        "remarque": coverage.get("remarque"),
        "produits": len(rows),
        "avec_prix": len(priced),
        "prix_median": median(row["prix"] for row in priced) if priced else None,
        "part_promo": len(promos) / len(priced) if priced else None,
        "remise_moyenne": sum(discount(row) for row in promos) / len(promos) if promos else None,
        "remise_max": max((discount(row) for row in promos), default=None),
        "note_moyenne": sum(row["note"] * row["avis"] for row in rated) / reviews if reviews else None,
        "avis": reviews,
        "part_marketplace": len(third) / len(sellers) if sellers else None,
        "marques": len(brands),
        "top_marques": brands.most_common(3),
        "listes": Counter(row["liste"] for row in rows).most_common(),
    }


def rayon_stats(rows):
    output = []
    for rayon in RAYONS:
        series = []
        for name in ENSEIGNES:
            prices = [row["prix"] for row in rows if row.get("rayon") == rayon and row["enseigne"] == name
                      and row["type"] == "rayon" and row.get("prix")]
            if not prices:
                continue
            subset = [row for row in rows if row.get("rayon") == rayon and row["enseigne"] == name and row.get("prix")]
            series.append({
                "enseigne": name, "n": len(prices), "min": min(prices), "q1": quantile(prices, .25),
                "mediane": quantile(prices, .5), "q3": quantile(prices, .75), "max": max(prices),
                "part_promo": sum(1 for row in subset if row.get("prix_barre")) / len(subset),
                "entree": min(subset, key=lambda row: row["prix"]),
            })
        if series:
            medians = [item["mediane"] for item in series]
            output.append({"rayon": rayon, "series": series,
                           "ecart": (max(medians) - min(medians)) / min(medians) if len(series) > 1 else None})
    return output


def price_duels(rows):
    by_ean = defaultdict(dict)
    for row in rows:
        if row.get("ean") and row.get("prix"):
            current = by_ean[row["ean"]].get(row["enseigne"])
            if current is None or row["prix"] < current["prix"]:
                by_ean[row["ean"]][row["enseigne"]] = row
    duels = []
    for ean, offers in by_ean.items():
        if len(offers) < 2:
            continue
        prices = {name: offer["prix"] for name, offer in offers.items()}
        low, high = min(prices.values()), max(prices.values())
        cheapest = sorted(name for name, price in prices.items() if price == low)
        title = min((offer["titre"] for offer in offers.values()), key=len)
        duels.append({"ean": ean, "titre": title, "offres": offers, "prix": prices, "min": low, "max": high,
                      "ecart": (high - low) / low, "moins_cher": cheapest if high > low else []})
    duels.sort(key=lambda duel: (-duel["ecart"], duel["titre"]))
    wins = Counter(name for duel in duels for name in duel["moins_cher"])
    return duels, wins


def bestsellers(rows):
    groups = {}
    for row in sorted((row for row in rows if row["type"] == "top"), key=lambda row: (row["position"], row["enseigne"])):
        key = row.get("ean") or normalize(row["titre"])
        groups.setdefault(key, {}).setdefault(row["enseigne"], row)
    ranking = []
    for group in groups.values():
        evidence = [group[name] for name in ENSEIGNES if name in group]
        ranking.append({"produit": evidence[0]["titre"], "score": len(evidence), "sources": evidence,
                        "prix": min((row["prix"] for row in evidence if row.get("prix")), default=None)})
    ranking.sort(key=lambda item: (-item["score"], min(row["position"] for row in item["sources"]), normalize(item["produit"])))
    return ranking


def evolution(rows, previous_rows):
    if previous_rows is None:
        return None
    before = {(row["enseigne"], row.get("ean") or row["url"]): row for row in previous_rows if row.get("prix")}
    moves = []
    for row in rows:
        old = before.get((row["enseigne"], row.get("ean") or row["url"]))
        if old and row.get("prix") and abs(row["prix"] - old["prix"]) >= 0.01:
            moves.append({"produit": row, "avant": old["prix"], "apres": row["prix"],
                          "variation": (row["prix"] - old["prix"]) / old["prix"]})
    moves.sort(key=lambda move: move["variation"])
    previous_keys = {(row["enseigne"], row.get("ean") or row["url"]) for row in previous_rows if row["type"] == "top"}
    entries = [row for row in rows if row["type"] == "top"
               and (row["enseigne"], row.get("ean") or row["url"]) not in previous_keys]
    return {"comparables": sum(1 for row in rows if (row["enseigne"], row.get("ean") or row["url"]) in before),
            "hausses": [move for move in moves if move["variation"] > 0][::-1],
            "baisses": [move for move in moves if move["variation"] < 0], "entrees_top": entries}


def analyse(report, previous=None):
    rows = unique_products(report["produits"])
    coverage = report["couverture"]
    retailers = [retailer_stats(name, [row for row in rows if row["enseigne"] == name], coverage.get(name, {}))
                 for name in ENSEIGNES if name in coverage]
    priced = [row for row in rows if row.get("prix")]
    promos = [row for row in priced if row.get("prix_barre")]
    duels, wins = price_duels(rows)
    brands = Counter(row["marque"] for row in rows if row.get("marque"))
    brand_split = {brand: Counter(row["enseigne"] for row in rows if row.get("marque") == brand)
                   for brand, _ in brands.most_common(12)}
    themes = {name: {theme: [h for h in headings if theme in theme_of(h)] for theme in THEMES}
              for name, headings in report.get("temps_forts", {}).items()}
    discounts = [discount(row) for row in promos]
    bins = [0, 10, 20, 30, 40, 50, 101]
    histogram = [{"de": low, "a": high, "n": sum(1 for value in discounts if low <= value < high)}
                 for low, high in zip(bins, bins[1:])]
    rated = sorted((row for row in rows if row.get("note") and (row.get("avis") or 0) >= 10),
                   key=lambda row: (-row["note"], -row["avis"]))
    return {
        "lignes": rows,
        "enseignes": retailers,
        "kpi": {
            "produits": len(rows),
            "avec_prix": len(priced),
            "enseignes_actives": sum(1 for item in retailers if item["produits"]),
            "enseignes_suivies": len(retailers),
            "part_promo": len(promos) / len(priced) if priced else None,
            "remise_moyenne": sum(discounts) / len(discounts) if discounts else None,
            "prix_median": median(row["prix"] for row in priced) if priced else None,
            "duels": len(duels),
            "marques": len(brands),
            "rayons": sum(1 for rayon in RAYONS if any(row.get("rayon") == rayon for row in rows)),
        },
        "rayons": rayon_stats(rows),
        "duels": duels,
        "victoires": wins,
        "marques": brands.most_common(12),
        "marques_enseignes": brand_split,
        "promos": sorted(promos, key=lambda row: -discount(row))[:12],
        "histogramme": histogram,
        "top": bestsellers(rows),
        "themes": themes,
        "temps_forts": report.get("temps_forts", {}),
        "mieux_notes": rated[:8],
        "evolution": evolution(rows, unique_products(previous["produits"]) if previous else None),
    }


def history(reports):
    """Série hebdomadaire par enseigne, du plus ancien au plus récent."""
    output = []
    for report in sorted(reports, key=lambda item: item["semaine"]):
        rows = unique_products(report["produits"])
        point = {"semaine": report["semaine"], "enseignes": {}}
        for name in ENSEIGNES:
            priced = [row for row in rows if row["enseigne"] == name and row.get("prix")]
            if priced:
                point["enseignes"][name] = {
                    "part_promo": sum(1 for row in priced if row.get("prix_barre")) / len(priced),
                    "produits": len(priced),
                }
        output.append(point)
    return output
