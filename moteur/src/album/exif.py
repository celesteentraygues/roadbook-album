"""Lecture des métadonnées d'un dossier de photos, via exiftool.

Adaptateur : c'est l'un des rares modules qui touche au disque et lance un
processus. Le noyau ne sait pas d'où viennent les photos.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from album.types import PhotoMeta

CHAMPS_EXIFTOOL = (
    "-DateTimeOriginal",
    "-GPSLatitude",
    "-GPSLongitude",
    "-ImageWidth",
    "-ImageHeight",
)
"""Les seuls champs demandés. exiftool lit les en-têtes sans décoder l'image."""

EXTENSIONS_BRUTES = frozenset({".dng", ".raw", ".arw", ".cr2", ".nef", ".orf", ".rw2"})
"""Formats bruts. Beaucoup d'appareils — les Pixel notamment — enregistrent
chaque prise deux fois : une fois en JPEG, une fois en brut. Mesuré sur un
vrai dossier : 278 fichiers `.dng` sur 279 dupliquaient exactement, à la
seconde et à la position près, un JPEG déjà présent."""


def analyser_date(valeur: str | None) -> int | None:
    """Convertit une date EXIF en millisecondes depuis l'époque Unix.

    L'EXIF porte une heure locale sans fuseau. On la lit comme si elle était
    en UTC : c'est délibéré. Le découpage ne compare que des durées entre
    photos d'un même voyage, et cette convention le met à l'abri des sauts
    d'une heure au passage d'un fuseau (spec §9).
    """
    if not valeur or len(valeur) < 19:
        return None
    try:
        instant = datetime.strptime(valeur[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    return int(instant.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _nombre(valeur: object) -> float | None:
    return float(valeur) if isinstance(valeur, (int, float)) else None


def depuis_lignes(lignes: Sequence[dict]) -> list[PhotoMeta]:
    """Transforme la sortie JSON d'exiftool en photos, dans l'ordre du temps.

    Fonction pure : c'est elle qui porte toute la logique, et elle se teste
    sur des dictionnaires fabriqués.

    Un fichier sans date de prise de vue est écarté — sans elle, il n'a pas
    de place dans un récit chronologique. Un fichier sans GPS est **gardé** :
    l'écarter est le travail du noyau, et on veut pouvoir les compter.
    """
    photos: list[PhotoMeta] = []
    for ligne in lignes:
        chemin = ligne.get("SourceFile")
        if not isinstance(chemin, str):
            continue
        taken_at = analyser_date(ligne.get("DateTimeOriginal"))
        if taken_at is None:
            continue
        photos.append(
            PhotoMeta(
                id=Path(chemin).name,
                chemin=chemin,
                taken_at=taken_at,
                lat=_nombre(ligne.get("GPSLatitude")),
                lon=_nombre(ligne.get("GPSLongitude")),
                width=int(ligne.get("ImageWidth") or 0),
                height=int(ligne.get("ImageHeight") or 0),
            )
        )
    photos.sort(key=lambda p: (p.taken_at, p.id))
    return photos


DECIMALES_POSITION = 5
"""Arrondi appliqué aux coordonnées avant de comparer deux photos.

Le JPEG et le brut d'une même prise ne portent pas les mêmes chiffres : le
premier arrondit ses coordonnées GPS, le second garde toute la précision.
Mesuré sur un vrai dossier : 54.6533972 contre 54.6533978, une différence à
la sixième décimale qui suffit à casser une comparaison stricte. Cinq
décimales valent environ un mètre au sol — assez pour reconnaître le même
déclenchement, trop peu pour confondre deux prises réellement distinctes."""


def _position_arrondie(photo: PhotoMeta) -> tuple[int, float | None, float | None]:
    lat = round(photo.lat, DECIMALES_POSITION) if photo.lat is not None else None
    lon = round(photo.lon, DECIMALES_POSITION) if photo.lon is not None else None
    return (photo.taken_at, lat, lon)


def ecarter_les_doublons_bruts(photos: Sequence[PhotoMeta]) -> list[PhotoMeta]:
    """Écarte un fichier brut quand la même prise existe déjà ailleurs.

    Un brut et son JPEG partagent l'instant et, à l'arrondi près, la
    position : ce n'est pas une seconde photo, c'est le même déclenchement
    enregistré deux fois par l'appareil. On ne garde que le format courant,
    plus léger à décoder pour tout ce qui suit — vignette, envoi au modèle.

    Un brut sans jumeau — le format courant a échoué à l'enregistrement, ou
    n'existe simplement pas — est gardé : rien ne prouve qu'il est en trop.
    """
    formats_courants = {
        _position_arrondie(p)
        for p in photos
        if Path(p.id).suffix.lower() not in EXTENSIONS_BRUTES
    }
    return [
        p
        for p in photos
        if Path(p.id).suffix.lower() not in EXTENSIONS_BRUTES
        or _position_arrondie(p) not in formats_courants
    ]


def lire_dossier(dossier: Path) -> list[PhotoMeta]:
    """Lit les métadonnées de toutes les photos d'un dossier, récursivement.

    `-n` demande des coordonnées numériques plutôt que « 38 deg 43' 20" N ».
    """
    if not dossier.is_dir():
        raise FileNotFoundError(f"dossier introuvable : {dossier}")

    resultat = subprocess.run(
        ["exiftool", "-j", "-n", "-r", *CHAMPS_EXIFTOOL, str(dossier)],
        capture_output=True,
        text=True,
        check=False,
    )
    # exiftool rend un code non nul quand le dossier ne contient aucune image
    # exploitable ; ce n'est pas une erreur pour nous.
    sortie = resultat.stdout.strip()
    if not sortie:
        return []
    return ecarter_les_doublons_bruts(depuis_lignes(json.loads(sortie)))

