"""Structures échangées par tout le pipeline.

Volontairement minimales : ces champs sont ce qu'on peut lire dans l'en-tête
EXIF sans décoder l'image (spec §5.1).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class LatLon:
    """Un point à la surface du globe, en degrés décimaux."""

    lat: float
    lon: float


@dataclass(frozen=True)
class PhotoMeta:
    """Tout ce que le pipeline connaît d'une photo."""

    id: str
    """Nom du fichier. Identifiant stable à l'intérieur d'un dossier."""

    chemin: str
    """Chemin absolu. Seul le récit en mode photos l'utilise, pour lire
    l'image ; le noyau ne s'en sert jamais."""

    taken_at: int
    """Instant de prise de vue, en millisecondes depuis l'époque Unix."""

    lat: float | None
    lon: float | None
    width: int
    height: int


class StageKind(str, Enum):
    """Nature d'une étape : un lieu de séjour, ou une journée de route."""

    SEJOUR = "sejour"
    TRANSIT = "transit"


@dataclass(frozen=True)
class Stage:
    """Une étape d'un voyage."""

    rank: int
    """Rang chronologique. Deux passages au même endroit produisent deux
    étapes de rangs différents (spec §4)."""

    start_at: int
    end_at: int
    photo_ids: tuple[str, ...]
    kind: StageKind
    name: str | None = None


@dataclass(frozen=True)
class Lieu:
    """Un lieu candidat, lu dans la base construite hors ligne."""

    nom: str
    pos: LatLon

    notoriete: int
    """Nombre de langues dans lesquelles le lieu porte un nom. Mesure la
    notoriété sans modèle : un lieu mondialement connu en a des dizaines,
    un hameau aucune (spec §5.3)."""

    categorie: str
    """Code de type GeoNames : « PPL » pour une localité, « CSTL » pour un
    château, etc. Conservé pour le départage et le débogage."""
