# Roadbook — d'un dossier de photos à la table des matières d'un album

Un voyage rentre à la maison sous la forme de quelques centaines de fichiers
que personne ne reverra. Ce projet les transforme en table des matières d'un
album photo familial, imprimable : des chapitres qui portent des noms de
moments plutôt que de communes, et pour chaque chapitre les quelques photos
qui méritent une page.

Mesuré sur un vrai voyage — 366 photos de deux jours en Irlande — la chaîne
retient 65 photos en 18 chapitres. Les six étapes géographiques du découpage
initial (« Donegal », « Dublin ») deviennent des moments qui se lisent à voix
haute : *La grande marée basse*, *Portraits au bord du vide*, *Le retour, la
nuit au-dessus de la France*.

## Le principe : le code mesure, le modèle juge, le code vérifie le jugement

Tout ce qui se calcule est calculé — distances, dates, lieux candidats — et
tout ce qui demande un avis est confié à un modèle de vision, dont la réponse
est ensuite vérifiée mécaniquement. Aucune photo ne peut disparaître en
silence : la table des matières recomposée est une suite de *frontières* sur
la liste des photos, pas une recopie de leurs identifiants, ce qui rend la
perte structurellement impossible.

La chaîne, dans l'ordre :

1. **Lecture EXIF** (`exif.py`) — dates, positions, écartement des doublons
   bruts (JPEG + RAW d'une même prise de vue).
2. **Découpage en étapes** (`stages.py`) — une rupture au-delà de 15 km.
   Le temps ne coupe jamais ; une nuit d'hôtel n'ouvre pas d'étape. Si
   *aucune* photo n'est géolocalisée — cas réel : 185 photos d'un appareil
   dont l'option était coupée — un second régime découpe sur les silences
   de plus de six heures.
3. **Nommage** (`nommage.py`, `lieux.py`) — le lieu le plus notoire de
   l'emprise, la notoriété étant le nombre de langues dans lesquelles
   GeoNames connaît le lieu. Une falaise mondialement connue bat l'hôtel
   voisin.
4. **Description** (`recit.py`) — chaque photo devient du texte : une
   description précise, et quatre champs qui serviront à choisir — `nature`,
   `personnes`, `apporte` (ce que cette photo apporte que les autres
   n'apporteraient pas), `reserves` (ce qui plaiderait contre son
   impression). Personne ne reverra l'image ensuite : ce qui n'est pas
   écrit là est perdu.
5. **Critique et recomposition** — le modèle dit ce qui ne va pas dans la
   table actuelle et la refait entièrement : fusions, scissions, noms.
   S'intéresser au nom des lieux fait aussi repérer les étapes mal
   découpées — c'est pour ça que le jugement du nommage précède celui du
   découpage.
6. **Choix** — de 0 à 5 photos par chapitre selon son importance. Zéro est
   une réponse acceptée : un vol retour dont les photos n'apportent rien
   n'obtient pas de page.

## Des décisions mesurées, pas devinées

Les réglages du projet sortent d'essais sur données réelles, et le commentaire
en face de chaque constante dit ce qui a été mesuré :

- **1024 px et non 512** : à 512 px, un flou de bougé ne se voit plus et un
  cadrage limite se juge mal — les réserves étaient aveugles sur leurs deux
  critères principaux. Le triple de jetons visuels est sans commune mesure
  avec des réserves qui ne veulent rien dire.
- **Des lots de 25 photos** : quand le contexte a saturé, c'est la taille
  des images qui a été réduite, pas celle des lots — rétrécir les lots
  multipliait les réamorçages jusqu'à porter la passe à une heure.
- **Six heures de silence** pour le découpage sans GPS : les nuits du
  dossier de test faisaient des trous de 12 à 21 heures, le plus long creux
  à l'intérieur d'une journée en faisait 6,3.
- **Trois erreurs, un seul traitement** : le réseau qui lâche, la réponse
  illisible et le fournisseur qui sort en erreur sont trois formes du même
  accident — aucune n'apprend quoi que ce soit sur les photos, toutes se
  rejouent (`erreurs.py`). Le fond du désaccord — une photo jamais décrite —
  fait toujours échouer.
- **Ce qui est décrit l'est pour de bon** : les descriptions sont écrites
  sur disque après chaque lot, et une passe qui redémarre ne redemande pas
  ce qu'elle sait. Leçon payée trois fois avant d'être apprise.

## Méthode

Développement guidé par les tests — 184 au moment d'écrire — et chaque
correction validée par **test de mutation** : la règle est sabotée dans une
copie de l'arbre, et un test doit mourir. Une mutation survivante est un trou
de couverture, et plusieurs l'ont été : le message d'erreur illisible du
fournisseur a survécu à sa première mutation, précisément l'endroit où
l'absence de test avait déjà coûté un diagnostic.

Le module d'appel au modèle est interchangeable : `recit.py` ne connaît de
son fournisseur qu'un objet avec `.responses.parse()`. L'API OpenAI et la
ligne de commande Claude Code (`client_claude.py`) s'injectent au même
endroit que les clients factices des tests.

## Installation

    brew install exiftool
    cd moteur && python3 -m venv .venv && source .venv/bin/activate
    pip install -e '.[dev]'
    pytest

## Utilisation

Le découpage seul, sans aucun appel réseau :

    python -m album.cli ~/Photos/Irlande --lieux lieux.sqlite

L'interface web locale — carte des étapes, ou frise chronologique quand
aucune photo n'est géolocalisée :

    python outils/vue.py ~/Photos/Irlande --lieux lieux.sqlite

La chaîne complète, jusqu'à la table des matières et au choix des photos
(`OPENAI_API_KEY` requis, compter une demi-heure pour quelques centaines de
photos) :

    python outils/vue.py ~/Photos/Irlande --lieux lieux.sqlite \
        --table --choisir --enregistrer album.json

`--client claude` passe par la ligne de commande Claude Code au lieu de
l'API : le modèle lit les fichiers avec son propre outillage. `--depuis
album.json` réaffiche une table déjà composée sans rien repayer.

## La base de lieux

Une seule fois, hors ligne, depuis un export GeoNames — ici l'Irlande et la
France :

    cd moteur && mkdir -p donnees-geonames && cd donnees-geonames
    for P in IE FR; do
        curl -O "https://download.geonames.org/export/dump/$P.zip"
        curl -o "noms-$P.zip" "https://download.geonames.org/export/dump/alternatenames/$P.zip"
        unzip -oq "$P.zip" && unzip -oq "noms-$P.zip" -d "noms-$P"
    done
    cat IE.txt FR.txt > dump.txt && cat noms-IE/IE.txt noms-FR/FR.txt > noms.txt
    cd ..
    python outils/construire_lieux.py --dump donnees-geonames/dump.txt \
        --noms donnees-geonames/noms.txt --classes P,S,T,L,H --sortie lieux.sqlite

Cinq classes, et chacune gagne sa place : **P** les localités, **S** les
monuments, **T** les reliefs — indispensable : Slieve League est une falaise,
sans T l'étape reste sans nom —, **L** les parcs, **H** l'eau.

## Structure du dépôt

    moteur/          le projet Python ; le paquet importable s'appelle `album`
      src/album/     la chaîne — chaque module dit ce qu'il fait et ce qu'il refuse de faire
      tests/         184 tests, dont les scénarios mesurés sur données réelles
      outils/        vue web locale, construction de la base de lieux
    docs/            la spécification, le plan de suivi, l'étude des imprimeurs

Les photos d'essai et les tables produites ne sont pas dans le dépôt, et n'y
ont jamais leur place : une table décrit des personnes reconnaissables, avec
l'heure et la position de chaque prise de vue.

## Ce que ça ne fait pas encore

Aucune mise en page ni export imprimable — la table des matières est le
produit de ce sous-projet. Les seuils du découpage sont des valeurs de départ
éprouvées sur deux voyages, pas un étalonnage systématique. Et le choix des
photos n'a pas de boucle de second jugement : le modèle tranche une fois.
