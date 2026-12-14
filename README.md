# Observatoire Bricolage

Site GitHub Pages de veille concurrentielle du bricolage en France. Chaque lundi, il relève les produits affichés
par les enseignes (prix, prix barré, marque, code EAN, note, vendeur, badges) et publie un tableau de bord :

- **Synthèse** : le constat de la semaine en titre, chiffres clés et prix médian par rayon.
- **Enseignes** : volume relevé, prix médian, part de promotions, remise moyenne, note moyenne, part de vendeurs tiers.
- **Prix par rayon** : fourchettes de prix (min, quartiles, médiane, max) sur un panier de rayons comparés.
- **Duels de prix** : produits identiques (même code EAN) vendus par plusieurs enseignes, avec l'écart de prix.
- **Promotions** : part de produits à prix barré, profondeur et distribution des remises, plus fortes remises.
- **Marques** : marques les plus visibles, réparties par enseigne.
- **Meilleures ventes** : listes « meilleures ventes » de chaque enseigne.
- **Temps forts** : titres de section des pages d'accueil, classés par thème (Noël, chauffage, prix, projets…).
- **Évolution** : variations de prix produit par produit et tendance promotionnelle, dès la deuxième semaine.
- **Produits** : explorateur filtrable et triable, export CSV.

Leroy Merlin est volontairement exclu du périmètre.

## Application (PWA) et archives

Le site s'installe comme une application sur ordinateur, Android et iPhone : bouton **Installer l'app**
dans l'en-tête (Chrome, Edge), ou **Partager → Sur l'écran d'accueil** sur iPhone.

- Chaque semaine a sa page `rapports/AAAA-WNN/` et son export CSV. Le sélecteur de l'en-tête et les liens
  « semaine précédente / suivante » permettent de passer d'une édition à l'autre. La page **Archives**
  liste toutes les éditions avec leurs chiffres clés et la tendance des promotions.
- Le service worker (`sw.js`, généré à chaque construction) garde en cache le site et les 8 dernières
  semaines : elles restent consultables hors connexion. Les pages sont toujours demandées au réseau
  d'abord, pour afficher le rapport le plus récent dès qu'une connexion est disponible.
- Le design est entièrement responsive (dès 360 px de large) et suit le mode clair ou sombre de l'appareil.

## Sources

| Enseigne | Données relevées |
|---|---|
| Castorama | Meilleures ventes de l'accueil et 5 pages rayons : prix, prix barré, EAN, note, avis, vendeur, badges |
| Brico Dépôt | Sélections de l'accueil (données Nuxt embarquées) : prix, prix barré, EAN, marque, étiquettes |
| E.Leclerc | 5 pages rayons : prix, prix barré, EAN, marque, note, avis, vendeur (marketplace) |
| Bricozor | Top des ventes, nouveautés et sélection de l'accueil : prix, marque |
| Lidl | 3 pages rayons (outils sans fil, chauffage, boîtes à outils) : prix, ancien prix, marque (Parkside, Tronic…) |
| Action | 2 pages rayons (éclairage, outils) : prix, EAN, nombre d'avis |

Rayons comparés : perceuses-visseuses, radiateurs électriques, nettoyeurs haute pression, ampoules LED,
boîtes et coffrets à outils. Ils se configurent dans `RAYONS` (`scripts/veille.py`), avec pour chaque rayon
des mots-clés qui écartent les accessoires listés par certaines pages.

Carrefour, Auchan, Conforama, Intermarché, Weldom, Lapeyre, Bricorama, L'Entrepôt du Bricolage, Bricoman (devenu Tecnomat), Brico Cash et Cdiscount
renvoient une protection anti-robot (Cloudflare, Incapsula, captcha) : ils ne sont pas collectés, et le
collecteur ne cherche pas à contourner ces protections. ManoMano, Bricomarché et Mr.Bricolage ont été retirés
en décembre 2026 : ManoMano refuse le robot (HTTP 403) y compris depuis GitHub Actions, et les deux autres
ne publient pas leurs produits dans le HTML. Pour ManoMano, la voie fiable est un flux produits officiel
(programme d'affiliation) ou une autorisation explicite du site.

## Collecte

- Seul le HTML public est lu : pas de compte, pas d'API privée. Le robot s'identifie (`ObservatoireBricolage`),
  respecte `robots.txt`, reste sur le domaine officiel et espace ses requêtes d'au moins 1,5 seconde.
- Un refus HTTP 403 ou 429 arrête la collecte de l'enseigne pour la semaine. Si toutes les enseignes sont
  inaccessibles, le script échoue et le dernier rapport reste publié.
- Les observations sont archivées dans `rapports/AAAA-WNN.json` (format version 2). Les indicateurs sont
  recalculés à chaque construction du site, ce qui permet de faire évoluer l'analyse sans perdre l'historique.

## Déployer sur GitHub Pages

1. Dans **Settings → Pages → Build and deployment**, sélectionnez **GitHub Actions** comme source.
2. Le workflow **Veille et publication Pages** publie le site à chaque push sur `main`.
3. Pour lancer un relevé immédiatement : **Actions → Veille et publication Pages → Run workflow**, avec
   **Lancer la collecte avant de publier** cochée.

Les créneaux de 7 h et 8 h UTC couvrent les deux décalages horaires de Paris : le script garde celui qui
correspond au lundi 9 h, heure locale. Le workflow enregistre le rapport sur `main` avec le jeton `GITHUB_TOKEN`.

## Tester et développer en local

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/veille.py                 # collecte (option --enseigne pour en cibler une)
python scripts/construire.py             # génère _site/
python -m http.server 3000 --directory _site
```

| Fichier | Rôle |
|---|---|
| `scripts/veille.py` | Collecte : client poli, extracteurs par enseigne, rapport JSON |
| `scripts/analyse.py` | Indicateurs : statistiques, duels EAN, thèmes, évolution |
| `scripts/construire.py` | Site statique et PWA : graphiques, explorateur, CSV, archives, manifeste, service worker |
| `scripts/icones.py` | Icônes de l'application, générées avec Pillow |
| `assets/site.css`, `assets/site.js` | Design responsive clair et sombre, installation, hors connexion, infobulles, courbes, filtres et tri |
