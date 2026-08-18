"""Ligne de commande : d'un dossier de photos à un découpage en étapes.

Adaptateur : le seul endroit qui touche au disque et écrit sur la sortie.

Seuls les étages déterministes vivent ici — découpage, puis nommage. Sans
base de lieux, les étapes ressortent sans nom ; le découpage, lui, ne dépend
d'aucune donnée extérieure et marche toujours. Tout ce qui appelle le modèle
passe par `outils/vue.py`.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from album import exif, geo, lieux as module_lieux, nommage as module_nommage
from album.nommage import NOMMAGE_DEFAUT, Nommage, NommageParams
from album.params import HEURE_MS, PARAMS_DEFAUT, StageParams
from album.stages import decouper
from album.types import PhotoMeta, Stage


@dataclasses.dataclass(frozen=True)
class Decoupage:
    """Un dossier découpé : les photos lues, et les étapes qu'elles forment.

    Les deux voyagent ensemble parce qu'une étape ne porte que des
    identifiants — sans les photos, on ne peut ni situer une étape ni la
    dater autrement que par ses bornes.
    """

    photos: list[PhotoMeta]
    etapes: list[Stage]

    def photos_de(self, etape: Stage) -> list[PhotoMeta]:
        """Les photos d'une étape, dans l'ordre du temps."""
        par_id = {photo.id: photo for photo in self.photos}
        return [par_id[identifiant] for identifiant in etape.photo_ids]

    @property
    def sans_position(self) -> int:
        """Photos datées mais sans coordonnées. Le découpage les ignore."""
        return sum(1 for photo in self.photos if geo.position(photo) is None)


def depuis_un_dossier(
    dossier: Path, params: StageParams = PARAMS_DEFAUT
) -> Decoupage:
    """Le chemin d'un dossier de photos, et rien d'autre, donne les étapes.

        >>> decoupage = depuis_un_dossier(Path("~/Photos/Irlande").expanduser())
        >>> [len(e.photo_ids) for e in decoupage.etapes]
    """
    photos = exif.lire_dossier(dossier)
    return Decoupage(photos=photos, etapes=decouper(photos, params))


MARGE_RECHERCHE_KM = 5.0
"""De combien on élargit l'emprise d'une étape pour chercher des lieux.

Le lieu qui nomme une étape n'est pas forcément dans le nuage : on
photographie un monument depuis l'extérieur, et le point d'une ville tombe
hors du rectangle de ses photos. Mesuré sur une journée à Dublin : à marge
nulle, la ville elle-même est absente de sa propre emprise.

Sert deux fois — à chercher les candidats, et à vérifier qu'un nom proposé
par le modèle existe alentour."""


def nommer_les_etapes(
    decoupage: Decoupage,
    base: module_lieux.BaseLieux | None,
    params: NommageParams = NOMMAGE_DEFAUT,
) -> list[Nommage | None]:
    """Un nommage par étape, ou `None` partout faute de base."""
    if base is None:
        return [None] * len(decoupage.etapes)

    resultats: list[Nommage | None] = []
    for etape in decoupage.etapes:
        positions = [p.pos for p in geo.photos_situees(decoupage.photos_de(etape))]
        sud_ouest, nord_est = geo.emprise(positions)
        proches = base.dans_emprise(sud_ouest, nord_est, MARGE_RECHERCHE_KM)
        resultats.append(module_nommage.nommer(positions, proches, params))
    return resultats


def _horodatage(millisecondes: int) -> str:
    return datetime.fromtimestamp(millisecondes / 1000, timezone.utc).isoformat()


def _instant(millisecondes: int) -> str:
    """Date courte. L'EXIF est lu comme de l'UTC, délibérément : ce qui
    s'affiche ici est donc l'heure locale de la prise de vue."""
    return datetime.fromtimestamp(millisecondes / 1000, timezone.utc).strftime(
        "%d/%m %H:%M"
    )


def resumer(
    decoupage: Decoupage,
    etape: Stage,
    nommage: Nommage | None = None,
    nom: str | None = None,
) -> str:
    """Une étape en deux ou trois lignes : quand, où, quelle ampleur, quels lieux.

    Un découpage ne se juge pas sur un nombre de photos. Il se juge sur les
    bornes de temps et sur la position — c'est là qu'on voit deux étapes au
    même endroit, ou une étape qui en mélange deux.
    """
    positions = [p.pos for p in geo.photos_situees(decoupage.photos_de(etape))]
    centre = geo.centroide(positions)
    sud_ouest, nord_est = geo.emprise(positions)
    heures = (etape.end_at - etape.start_at) / HEURE_MS
    intitule = nom or (nommage.nom if nommage else None) or "(sans nom)"

    lignes = [
        f"  {etape.rank + 1:2d}. {intitule} — {etape.kind.value}, "
        f"{len(etape.photo_ids)} photos, {heures:.1f} h",
        f"      {_instant(etape.start_at)} → {_instant(etape.end_at)}   "
        f"{centre.lat:9.4f}, {centre.lon:9.4f}   "
        f"étendue {geo.distance_km(sud_ouest, nord_est):6.1f} km",
    ]

    return "\n".join(lignes)


def en_json(
    decoupage: Decoupage,
    params: StageParams,
    nommages: Sequence[Nommage | None] | None = None,
) -> dict:
    """Rend le document final, prêt à sérialiser.

    Les paramètres y figurent : un découpage ne veut rien dire sans les
    seuils qui l'ont produit, et on veut pouvoir comparer deux sorties.
    """
    if nommages is None:
        nommages = [None] * len(decoupage.etapes)

    etapes = []
    for etape, nommage in zip(decoupage.etapes, nommages):
        positions = [p.pos for p in geo.photos_situees(decoupage.photos_de(etape))]
        sud_ouest, nord_est = geo.emprise(positions)
        photos = list(etape.photo_ids)
        etapes.append(
            {
                "rang": etape.rank,
                "nature": etape.kind.value,
                "nom": (etape.name or (None if nommage is None else nommage.nom)),
                "nom_du_modele": etape.name is not None,
                "debut": _horodatage(etape.start_at),
                "fin": _horodatage(etape.end_at),
                "photos_totales": len(etape.photo_ids),
                "emprise": {
                    "sud_ouest": [sud_ouest.lat, sud_ouest.lon],
                    "nord_est": [nord_est.lat, nord_est.lon],
                },
                "photos": photos,
            }
        )

    return {
        "parametres": {
            "distance_de_rupture_km": params.break_distance_km,
            "duree_minimale_ms": params.min_duration_ms,
            "photos_minimales": params.min_photos,
        },
        "photos_lues": len(decoupage.photos),
        "photos_sans_position": decoupage.sans_position,
        "nombre_etapes": len(decoupage.etapes),
        "etapes": etapes,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Lire un dossier, le découper, l'afficher.

    Une seule option de réglage : la distance de rupture est le seul des
    trois seuils qu'on fait réellement varier. Les deux autres se changent
    dans `params.py`, où ils sont documentés.
    """
    analyseur = argparse.ArgumentParser(
        description="Découpe un dossier de photos en étapes de voyage."
    )
    analyseur.add_argument("dossier", type=Path, help="Dossier de photos, lu récursivement.")
    analyseur.add_argument(
        "--distance",
        type=float,
        default=PARAMS_DEFAUT.break_distance_km,
        metavar="KM",
        help=f"Distance de rupture (défaut : {PARAMS_DEFAUT.break_distance_km}).",
    )
    analyseur.add_argument(
        "--lieux",
        type=Path,
        metavar="CHEMIN",
        help="Base de lieux SQLite. Sans elle, les étapes restent sans nom.",
    )
    analyseur.add_argument(
        "--sortie", type=Path, metavar="CHEMIN", help="Écrit le découpage en JSON."
    )
    arguments = analyseur.parse_args(argv)

    params = dataclasses.replace(PARAMS_DEFAUT, break_distance_km=arguments.distance)
    decoupage = depuis_un_dossier(arguments.dossier, params)

    chemin = arguments.lieux if arguments.lieux and arguments.lieux.is_file() else None
    base = module_lieux.BaseLieux(chemin) if chemin else None
    try:
        nommages = nommer_les_etapes(decoupage, base)
        noms = [n.nom if n else None for n in nommages]
    finally:
        if base is not None:
            base.fermer()

    print(
        f"{len(decoupage.photos)} photos, dont {decoupage.sans_position} sans position"
        f" — {len(decoupage.etapes)} étapes"
    )
    for etape, nommage, nom in zip(decoupage.etapes, nommages, noms):
        print(resumer(decoupage, etape, nommage, nom))

    if arguments.sortie:
        arguments.sortie.write_text(
            json.dumps(en_json(decoupage, params, nommages), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Écrit dans {arguments.sortie}.")

    return 0


if __name__ == "__main__":  # pragma: no cover — la garde est le point d'entrée
    raise SystemExit(main())
