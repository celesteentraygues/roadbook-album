"""Nommage d'une étape par le lieu qui explique le mieux ses photos.

Fonction pure : elle reçoit des positions et une liste de lieux candidats, et
ne sait pas d'où viennent les uns ni les autres.

La règle, tranchée en conception : on ne cherche pas ce qui est près du
point unique, on cherche quel lieu explique le plus de photos, puis on
préfère le plus notoire (spec §5.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from album import geo
from album.types import LatLon, Lieu


@dataclass(frozen=True)
class NommageParams:
    rayon_couverture_km: float
    """Distance en deçà de laquelle une photo « appartient » à un lieu."""

    part_minimale: float
    """Fraction des photos qu'un candidat doit expliquer pour rester en lice.
    Écarte le hameau voisin qui n'explique rien."""



NOMMAGE_DEFAUT = NommageParams(rayon_couverture_km=0.5, part_minimale=0.15)


@dataclass(frozen=True)
class Candidat:
    lieu: Lieu
    couverture: int
    """Nombre de photos de l'étape à portée de ce lieu."""

    part: float
    """Cette couverture rapportée au nombre total de photos."""


@dataclass(frozen=True)
class Nommage:
    nom: str | None
    couverture: int


def classer(
    positions: Sequence[LatLon], lieux: Sequence[Lieu], params: NommageParams
) -> list[Candidat]:
    """Candidats retenus, du meilleur au moins bon.

    Ordre : notoriété d'abord, puis couverture, puis nom — les deux derniers
    critères ne servent qu'à départager, mais ils rendent le résultat
    reproductible, ce qu'un tri sur la seule notoriété ne serait pas.
    """
    if not positions:
        raise ValueError("nommage : aucune position")

    candidats: list[Candidat] = []
    for lieu in lieux:
        couverture = sum(
            1
            for position in positions
            if geo.distance_km(position, lieu.pos) <= params.rayon_couverture_km
        )
        part = couverture / len(positions)
        if couverture > 0 and part >= params.part_minimale:
            candidats.append(Candidat(lieu=lieu, couverture=couverture, part=part))

    candidats.sort(key=lambda c: (-c.lieu.notoriete, -c.couverture, c.lieu.nom))
    return candidats


def nommer(
    positions: Sequence[LatLon], lieux: Sequence[Lieu], params: NommageParams
) -> Nommage:
    """Nom retenu pour une étape, ou None si aucun lieu ne l'explique."""
    candidats = classer(positions, lieux, params)
    if not candidats:
        return Nommage(nom=None, couverture=0)

    meilleur = candidats[0]
    return Nommage(nom=meilleur.lieu.nom, couverture=meilleur.couverture)



