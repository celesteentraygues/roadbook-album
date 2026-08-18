"""Les seuils réglables du découpage en étapes.

Aucune de ces valeurs n'est devinable : se tromper donne soit une seule
étape pour deux semaines, soit quarante micro-étapes illisibles. Ce sont des
valeurs de départ éprouvées sur deux voyages réels, pas un étalonnage.
"""

from __future__ import annotations

from dataclasses import dataclass

HEURE_MS: int = 3_600_000
JOUR_MS: int = 24 * HEURE_MS


@dataclass(frozen=True)
class StageParams:
    break_distance_km: float
    """D — au-delà de cette distance du représentant, une étape s'ouvre."""

    min_duration_ms: int
    """T_min — sous cette durée, une étape est candidate à la consolidation."""

    min_photos: int
    """N_min — sous ce nombre de photos, idem."""

    rupture_temps_ms: int = 6 * HEURE_MS
    """Le seuil de l'autre régime : celui des dossiers sans aucune position.

    Il ne participe jamais au découpage par la distance — le temps n'y coupe
    rien, et une nuit d'hôtel au même endroit n'ouvre pas d'étape. Il ne sert
    que lorsqu'il ne reste rien d'autre à mesurer.

    Six heures, sur un dossier vietnamien de 185 photos sans GPS : les nuits
    y font des trous de 12 à 21 heures, et le plus long creux à l'intérieur
    d'une journée en fait 6,3. Le seuil sépare donc les journées, et coupe
    aussi les longues soirées — que le modèle recollera s'il les juge d'un
    seul tenant."""


PARAMS_DEFAUT = StageParams(
    break_distance_km=15.0,
    min_duration_ms=3 * HEURE_MS,
    min_photos=5,
)
