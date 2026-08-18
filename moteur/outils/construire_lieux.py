"""Construit la base de lieux depuis un export GeoNames.

Hors ligne, une seule fois. Rien de ce script ne tourne au moment du récit.

À télécharger sur https://download.geonames.org/export/dump/ :

  cities500.zip        ~10 Mo   les localités de plus de 500 habitants
  allCountries.zip     ~350 Mo  tout, monuments compris
  alternateNamesV2.zip ~200 Mo  les noms dans les autres langues

Commencez par `cities500` : c'est rapide et suffisant pour nommer des étapes
par leur ville. Passez à `allCountries` avec `--classes P,S` quand vous
voudrez que les monuments concurrencent les localités.

Usage :

  python outils/construire_lieux.py \\
      --dump donnees-geonames/cities500.txt \\
      --noms donnees-geonames/alternateNamesV2.txt \\
      --sortie lieux.sqlite
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from album.lieux import construire  # noqa: E402
from album.types import LatLon, Lieu  # noqa: E402

from collections.abc import Iterator  # noqa: E402

LANGUES_NON_PERTINENTES = frozenset({"link", "wkdt", "post", "iata", "icao", "faac",
                                     "abbr", "unlc", "phon", "piny", "tcid"})
"""Codes de la colonne « langue » qui ne désignent pas une langue : liens
Wikipédia, identifiants Wikidata, codes postaux, codes d'aéroport. Les
compter gonflerait la notoriété sans rapport avec la célébrité du lieu."""


CODES_SANS_INTERET = frozenset({
    "HTL", "REST", "MKT", "MALL", "BAR", "SHOP", "SUPM", "PKLT", "PKSTN",
    "STNB", "STNS", "BLDG", "BLDO", "CTRB", "CTRM", "GARG", "BANK", "PO",
    "PS", "PSTB", "WHRF", "STNF", "STNM",
})
"""Codes de type qu'on n'importe pas : hôtels, restaurants, marchés, centres
commerciaux, parkings, gares routières, immeubles de bureaux, banques.

Ce sont des lieux réels, et la base en compte des milliers — près de 14 000
hôtels pour la seule Irlande et la France. Mais on ne titre pas un chapitre
d'album de voyage du nom de l'hôtel où l'on a dormi ni du supermarché d'à
côté, et un hôtel voisin d'un monument couvre exactement les mêmes photos que
lui. Les laisser, c'est laisser le calcul proposer « Hilton Dublin
Kilmainham » à côté de « Kilmainham Gaol »."""


def compter_les_langues(chemin_noms: Path) -> dict[int, int]:
    """Nombre de langues distinctes par identifiant GeoNames.

    C'est la mesure de notoriété : un lieu mondialement connu porte un nom
    dans des dizaines de langues, un hameau dans aucune.
    """
    langues: dict[int, set[str]] = defaultdict(set)
    with chemin_noms.open(encoding="utf-8") as fichier:
        for ligne in fichier:
            colonnes = ligne.rstrip("\n").split("\t")
            if len(colonnes) < 4:
                continue
            try:
                identifiant = int(colonnes[1])
            except ValueError:
                continue
            langue = colonnes[2].strip().lower()
            if langue and langue not in LANGUES_NON_PERTINENTES:
                langues[identifiant].add(langue)
    return {identifiant: len(codes) for identifiant, codes in langues.items()}


def lire_le_dump(
    chemin_dump: Path, classes: set[str], notoriete: dict[int, int]
) -> Iterator[Lieu]:
    """Parcourt l'export principal et rend les lieux retenus.

    Format GeoNames : 19 colonnes séparées par des tabulations. On utilise
    l'identifiant (0), le nom (1), la latitude (4), la longitude (5), la
    classe (6) et le code de type (7).
    """
    with chemin_dump.open(encoding="utf-8") as fichier:
        for ligne in fichier:
            colonnes = ligne.rstrip("\n").split("\t")
            if len(colonnes) < 8:
                continue
            if colonnes[6] not in classes:
                continue
            if colonnes[7] in CODES_SANS_INTERET:
                continue
            try:
                identifiant = int(colonnes[0])
                lat = float(colonnes[4])
                lon = float(colonnes[5])
            except ValueError:
                continue
            nom = colonnes[1].strip()
            if not nom:
                continue
            yield Lieu(
                nom=nom,
                pos=LatLon(lat, lon),
                notoriete=notoriete.get(identifiant, 0),
                categorie=colonnes[7] or colonnes[6],
            )


def main() -> None:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--dump", type=Path, required=True)
    analyseur.add_argument("--noms", type=Path, required=True)
    analyseur.add_argument("--sortie", type=Path, default=Path("lieux.sqlite"))
    analyseur.add_argument(
        "--classes",
        default="P",
        help="Classes GeoNames à retenir, séparées par des virgules. "
             "P = localités, S = sites et monuments, T = reliefs.",
    )
    analyseur.add_argument(
        "--notoriete-minimale",
        type=int,
        default=0,
        help="Écarte les lieux sous ce nombre de langues. Utile avec "
             "allCountries pour ne garder que ce qui est vraiment connu.",
    )
    arguments = analyseur.parse_args()

    print(f"Lecture des noms alternatifs depuis {arguments.noms}…", flush=True)
    notoriete = compter_les_langues(arguments.noms)
    print(f"  {len(notoriete)} lieux portent au moins un nom étranger.")

    classes = {c.strip().upper() for c in arguments.classes.split(",") if c.strip()}
    print(f"Lecture de {arguments.dump} (classes {sorted(classes)})…", flush=True)
    retenus = [
        lieu
        for lieu in lire_le_dump(arguments.dump, classes, notoriete)
        if lieu.notoriete >= arguments.notoriete_minimale
    ]

    ecrits = construire(arguments.sortie, retenus)
    print(f"{ecrits} lieux écrits dans {arguments.sortie}.")


if __name__ == "__main__":
    main()
