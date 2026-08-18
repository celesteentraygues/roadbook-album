"""Boîte à outils géométrique. Ne connaît ni voyage ni étape, seulement des points."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from album.types import LatLon, PhotoMeta

RAYON_TERRE_KM: float = 6371.0088
"""Rayon moyen de la Terre (IUGG). Constante physique, pas un réglage."""

TOLERANCE_ZERO_DEG: float = 1e-6
"""Tolérance de comparaison à zéro, environ 11 cm. Garde contre le bruit
flottant, pas un seuil que la calibration améliorerait."""

LATITUDE_MAX_DEG: float = 90.0
LONGITUDE_MAX_DEG: float = 180.0
"""Bornes du système de coordonnées. Comme le rayon terrestre, ce sont des
définitions, pas des réglages : rien à calibrer, mais rien d'anonyme non plus."""


def distance_km(a: LatLon, b: LatLon) -> float:
    """Distance orthodromique entre deux points, en kilomètres (haversine)."""
    d_lat = radians(b.lat - a.lat)
    d_lon = radians(b.lon - a.lon)
    lat1 = radians(a.lat)
    lat2 = radians(b.lat)
    h = sin(d_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(d_lon / 2) ** 2
    return 2 * RAYON_TERRE_KM * asin(min(1.0, sqrt(h)))


def position(photo: PhotoMeta) -> LatLon | None:
    """Position exploitable d'une photo, ou None.

    Écarte le point (0, 0) au large du golfe de Guinée : c'est la valeur par
    défaut de beaucoup d'appareils mal configurés, et la laisser passer
    fabriquerait une étape fantôme dans l'Atlantique.
    """
    if photo.lat is None or photo.lon is None:
        return None
    if abs(photo.lat) > LATITUDE_MAX_DEG or abs(photo.lon) > LONGITUDE_MAX_DEG:
        return None
    if abs(photo.lat) < TOLERANCE_ZERO_DEG and abs(photo.lon) < TOLERANCE_ZERO_DEG:
        return None
    return LatLon(photo.lat, photo.lon)


def centroide(points: Sequence[LatLon]) -> LatLon:
    """Moyenne arithmétique d'un ensemble de points.

    Ne gère pas le passage de l'antiméridien : acceptable parce que cette
    fonction ne sert qu'à l'intérieur d'une étape, dont l'étendue est bornée
    par la distance de rupture.
    """
    if not points:
        raise ValueError("centroïde : ensemble de points vide")
    return LatLon(
        sum(p.lat for p in points) / len(points),
        sum(p.lon for p in points) / len(points),
    )


def emprise(points: Sequence[LatLon]) -> tuple[LatLon, LatLon]:
    """Rectangle englobant, rendu par ses coins sud-ouest et nord-est.

    Sert au nommage : c'est dans cette fenêtre qu'on cherche les lieux
    candidats (spec §5.3).
    """
    if not points:
        raise ValueError("emprise : ensemble de points vide")
    return (
        LatLon(min(p.lat for p in points), min(p.lon for p in points)),
        LatLon(max(p.lat for p in points), max(p.lon for p in points)),
    )


@dataclass(frozen=True)
class PhotoSituee:
    photo: PhotoMeta
    pos: LatLon


def photos_situees(photos: Iterable[PhotoMeta]) -> list[PhotoSituee]:
    """Photos géolocalisées, dans l'ordre du temps.

    Point d'entrée unique de tous les algorithmes : le découpage n'utilise que
    les photos géolocalisées et travaille dans l'ordre chronologique.
    Centraliser les deux ici évite de l'oublier ailleurs.

    Le tri départage les horodatages identiques par identifiant. L'ordre de
    lecture d'un dossier n'est garanti par rien, et deux rafales de même
    seconde produiraient sinon des étapes différentes d'une exécution à
    l'autre.
    """
    situees = [
        PhotoSituee(photo, pos) for photo in photos if (pos := position(photo)) is not None
    ]
    situees.sort(key=lambda p: (p.photo.taken_at, p.photo.id))
    return situees
