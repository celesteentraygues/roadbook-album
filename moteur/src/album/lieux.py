"""Base de lieux : construction et interrogation par emprise.

Adaptateur : c'est du SQLite, donc du disque. Le nommage, lui, est pur — il
reçoit une liste de `Lieu` et n'a jamais vu la base.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from math import cos, radians
from pathlib import Path

from album.types import LatLon, Lieu

KM_PAR_DEGRE_LATITUDE: float = 111.32
"""Un degré de latitude vaut environ 111 km partout. Constante géodésique,
pas un réglage. On l'utilise pour convertir une marge en kilomètres en une
marge en degrés — grossièrement, ce qui suffit à élargir une fenêtre de
recherche."""

LATITUDE_MAX_UTILE_DEG: float = 89.0
"""Plafond appliqué à la latitude avant de calculer le rétrécissement en
longitude. À 90° le cosinus s'annule et la marge deviendrait infinie. Aucun
lieu de la base ne se trouve sur un pôle, donc plafonner ici ne perd rien."""

RETRECISSEMENT_MINIMAL: float = 1e-6
"""Garde contre une division par zéro, au même titre que la tolérance de
comparaison à zéro de `geo.py`. Ce n'est pas un réglage."""

_SCHEMA = """
CREATE TABLE lieu (
    nom        TEXT    NOT NULL,
    lat        REAL    NOT NULL,
    lon        REAL    NOT NULL,
    notoriete  INTEGER NOT NULL,
    categorie  TEXT    NOT NULL
);
CREATE INDEX idx_lieu_position ON lieu (lat, lon);
"""


def construire(chemin_base: Path, entrees: Iterable[Lieu]) -> int:
    """Écrit une base de lieux, en écrasant celle qui existe.

    Rend le nombre d'entrées écrites.
    """
    chemin_base = Path(chemin_base)
    chemin_base.parent.mkdir(parents=True, exist_ok=True)
    chemin_base.unlink(missing_ok=True)

    connexion = sqlite3.connect(chemin_base)
    try:
        connexion.executescript(_SCHEMA)
        lignes = [
            (lieu.nom, lieu.pos.lat, lieu.pos.lon, lieu.notoriete, lieu.categorie)
            for lieu in entrees
        ]
        connexion.executemany(
            "INSERT INTO lieu (nom, lat, lon, notoriete, categorie) VALUES (?, ?, ?, ?, ?)",
            lignes,
        )
        connexion.commit()
        return len(lignes)
    finally:
        connexion.close()


class BaseLieux:
    """Accès en lecture seule à la base de lieux."""

    def __init__(self, chemin_base: Path) -> None:
        chemin_base = Path(chemin_base)
        if not chemin_base.is_file():
            raise FileNotFoundError(
                f"base de lieux introuvable : {chemin_base}. "
                "Construisez-la avec outils/construire_lieux.py."
            )
        self._connexion = sqlite3.connect(f"file:{chemin_base}?mode=ro", uri=True)

    def dans_emprise(
        self, sud_ouest: LatLon, nord_est: LatLon, marge_km: float
    ) -> list[Lieu]:
        """Lieux contenus dans le rectangle, élargi d'une marge.

        La marge existe parce que le lieu qui nomme une étape n'est pas
        forcément à l'intérieur du nuage de photos : on photographie un
        monument depuis l'extérieur.

        L'ordre de sortie est explicitement trié : sans `ORDER BY`, SQLite
        ne garantit rien, et le nommage doit être reproductible.
        """
        marge_lat = marge_km / KM_PAR_DEGRE_LATITUDE
        # Un degré de longitude rétrécit avec la latitude ; on prend la marge
        # la plus large des deux bords, quitte à ratisser un peu trop large.
        latitude_extreme = max(abs(sud_ouest.lat), abs(nord_est.lat))
        retrecissement = max(
            cos(radians(min(latitude_extreme, LATITUDE_MAX_UTILE_DEG))),
            RETRECISSEMENT_MINIMAL,
        )
        marge_lon = marge_lat / retrecissement

        lignes = self._connexion.execute(
            """
            SELECT nom, lat, lon, notoriete, categorie
            FROM lieu
            WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
            ORDER BY notoriete DESC, nom ASC
            """,
            (
                sud_ouest.lat - marge_lat,
                nord_est.lat + marge_lat,
                sud_ouest.lon - marge_lon,
                nord_est.lon + marge_lon,
            ),
        ).fetchall()

        return [
            Lieu(nom=nom, pos=LatLon(lat, lon), notoriete=notoriete, categorie=categorie)
            for nom, lat, lon, notoriete, categorie in lignes
        ]

    def fermer(self) -> None:
        self._connexion.close()
