# Observatoire Bricolage

Site GitHub Pages consacré à la veille concurrentielle du bricolage en France.
Il présente le dernier rapport, une infographie HTML par semaine et les archives.
Le périmètre couvre Castorama, Brico Dépôt, Bricomarché, Mr.Bricolage et ManoMano.

## Déployer sur GitHub Pages

1. Dans **Settings → Pages → Build and deployment**, sélectionnez **GitHub Actions** comme source. Le dépôt public peut utiliser GitHub Pages et les runners Linux standard de GitHub Actions sans abonnement payant. Le projet utilise Python et deux bibliothèques libres. Aucun secret d’API n’est requis.
2. Fusionnez la pull request dans `main`. Le workflow **Veille et publication Pages** publie le site à chaque push sur cette branche. L’URL est affichée dans le job de publication et dans les paramètres Pages.
3. Pour déclencher un nouveau relevé immédiatement, utilisez **Actions → Veille et publication Pages → Run workflow** sur `main` avec **Lancer la collecte avant de publier** cochée. Décochez cette option pour republier les rapports présents dans le dépôt.

Les créneaux GitHub Actions de 7 h et 8 h UTC couvrent les deux décalages de Paris. Le script sélectionne celui qui correspond au lundi à 9 h, heure locale. GitHub peut retarder un démarrage et suspendre les planifications d’un dépôt public inactif pendant 60 jours.

Le workflow archive les observations dans `rapports/AAAA-WNN.json` sur la branche principale, avec le jeton automatique `GITHUB_TOKEN` et la permission `contents: write`. Une nouvelle collecte dans la même semaine met à jour son rapport. La publication suit dans la même exécution. Si une règle de protection interdit les commits de GitHub Actions sur la branche principale, l’archivage échoue et le site déjà publié reste disponible. Après un conflit avec un push concurrent, relancez le workflow.

## Collecte et classement

- Les pages d’accueil et les pages complémentaires figurent dans `PAGES` dans `scripts/veille.py`. Le scraper lit uniquement le HTML public des domaines autorisés, avec un User-Agent compatible et identifié, un contrôle de `robots.txt`, des requêtes espacées et des délais bornés. Un refus HTTP ou une limitation de débit interrompt la collecte de l’enseigne pour cette exécution.
- Un produit entre dans le classement quand sa carte apparaît dans un bloc explicitement étiqueté « Meilleures ventes », « Top ventes » ou équivalent. Les sélecteurs ciblent les blocs identifiés dans le HTML. Une liste JavaScript dont le contenu ne figure pas dans le HTML peut ne produire aucune observation. Les promotions et les recommandations seules sont écartées.
- Les intitulés identiques après normalisation des accents, de la casse et de la ponctuation sont regroupés. Chaque enseigne apporte un point au maximum. La meilleure position d’affichage dans une liste, puis l’ordre alphabétique, départagent les égalités. La position d’affichage est un ordre de relevé des cartes. Les scores et les positions ne fournissent aucun volume de vente.
- Le rapport conserve jusqu’à 20 produits, les liens vers les pages et fiches sources, la date de collecte et la couverture par enseigne. Zéro signal indique que les pages lues n’ont fourni aucun bloc exploitable. Si les cinq enseignes sont indisponibles, le script échoue et conserve le dernier rapport.

## Tester et développer en local

Python 3.12 est utilisé dans GitHub Actions.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/construire.py
python -m http.server 3000 --directory _site
```

Ouvrez `http://localhost:3000`. La construction et les tests fonctionnent hors ligne une fois les bibliothèques installées. Pour actualiser les rapports à partir des sites publics, exécutez `python scripts/veille.py` avant la construction. L’infographie se trouve à `rapports/AAAA-WNN/infographie.html` dans la sortie du générateur et dispose d’une mise en page pour l’impression PDF depuis le navigateur.
