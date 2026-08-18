"""Découpage d'une sélection de photos en étapes.

Une seule condition ouvre une étape : la distance. Le temps ne coupe jamais —
une nuit d'hôtel ou une journée sans photo au même endroit ne créent pas de
rupture, et c'est ce qui donne à l'étape sa durée variable (spec §5.2).

Sauf quand il n'y a aucune position. C'est un second régime, pas un
assouplissement du premier : mesuré sur un dossier de 185 photos prises au
Vietnam, pas un fichier ne portait de coordonnées — l'option était coupée
dans l'appareil. Rendre zéro étape pour un voyage de huit jours serait un
piège ; il reste le temps, et les nuits s'y voient parfaitement.

Ce module ne juge rien. Il ne sait pas qu'une randonnée forme un tout, qu'un
réseau faible fabrique des sauts, qu'un détour n'en est pas un. Il découpe
sur ce qu'il mesure, et laisse ces questions au modèle, qui voit les photos
— voir `recit.proposition`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from album import geo
from album.params import StageParams
from album.types import LatLon, PhotoMeta, Stage, StageKind


@dataclass
class _EtapeEnCours:
    """Accumulateur mutable, interne au découpage."""

    photos: list[geo.PhotoSituee] = field(default_factory=list)

    def ajouter(self, situee: geo.PhotoSituee) -> None:
        self.photos.append(situee)

    @property
    def representant(self) -> LatLon:
        """Point de comparaison pendant l'accumulation.

        Le centroïde suffit et coûte O(n) : il ne sert qu'à décider de la
        prochaine rupture, jamais à représenter l'étape. Une étape figée ne
        porte aucune coordonnée — le nommage travaille sur le nuage entier.
        """
        return geo.centroide([p.pos for p in self.photos])

    @property
    def duree_ms(self) -> int:
        return self.photos[-1].photo.taken_at - self.photos[0].photo.taken_at

    def figer(self, rang: int, kind: StageKind) -> Stage:
        return Stage(
            rank=rang,
            start_at=self.photos[0].photo.taken_at,
            end_at=self.photos[-1].photo.taken_at,
            photo_ids=tuple(p.photo.id for p in self.photos),
            kind=kind,
        )


def decouper(photos: Iterable[PhotoMeta], params: StageParams) -> list[Stage]:
    """Découpe une sélection de photos en étapes, transits consolidés.

    Deux régimes, et le premier prime : dès qu'une seule photo est située, on
    découpe par la distance et les photos sans position sont ignorées, comme
    elles l'ont toujours été. Ce n'est que si aucune ne l'est qu'on se rabat
    sur le temps.
    """
    situees = geo.photos_situees(photos)
    if situees:
        groupes = _consolider_les_transits(
            _decouper_par_distance(situees, params), params
        )
        return _figer(groupes)

    return _decouper_par_le_temps(photos, params)


def _decouper_par_le_temps(
    photos: Iterable[PhotoMeta], params: StageParams
) -> list[Stage]:
    """Le régime des dossiers sans position : une rupture par long silence.

    Aucune étape n'y est marquée transit. Sans coordonnées, rien ne dit
    qu'on a bougé — une longue route et une grasse matinée laissent le même
    trou. Décider qu'un groupe de photos est un trajet demande de les voir,
    et c'est le travail du modèle, pas celui d'un seuil.
    """
    ordonnees = sorted(photos, key=lambda p: (p.taken_at, p.id))
    if not ordonnees:
        return []

    groupes: list[list[PhotoMeta]] = [[ordonnees[0]]]
    for photo in ordonnees[1:]:
        if photo.taken_at - groupes[-1][-1].taken_at > params.rupture_temps_ms:
            groupes.append([])
        groupes[-1].append(photo)

    return [
        Stage(
            rank=rang,
            start_at=groupe[0].taken_at,
            end_at=groupe[-1].taken_at,
            photo_ids=tuple(p.id for p in groupe),
            kind=StageKind.SEJOUR,
        )
        for rang, groupe in enumerate(groupes)
    ]


def _decouper_par_distance(
    situees: list[geo.PhotoSituee], params: StageParams
) -> list[_EtapeEnCours]:
    etapes: list[_EtapeEnCours] = []
    courante = _EtapeEnCours()
    courante.ajouter(situees[0])

    for situee in situees[1:]:
        if geo.distance_km(situee.pos, courante.representant) > params.break_distance_km:
            etapes.append(courante)
            courante = _EtapeEnCours()
        courante.ajouter(situee)

    etapes.append(courante)
    return etapes


_Groupe = tuple[_EtapeEnCours, StageKind]


def _consolider_les_transits(
    brutes: list[_EtapeEnCours], params: StageParams
) -> list[_Groupe]:
    """Fusionne les suites de micro-étapes en une étape de nature transit.

    Une journée de route, avec une photo tous les 50 km, produirait sinon une
    dizaine de micro-étapes illisibles.
    """
    resultat: list[_Groupe] = []
    tampon: list[_EtapeEnCours] = []

    def vider_le_tampon() -> None:
        if not tampon:
            return
        fusion = _EtapeEnCours(photos=[p for etape in tampon for p in etape.photos])
        resultat.append((fusion, StageKind.TRANSIT))
        tampon.clear()

    for etape in brutes:
        est_micro = (
            etape.duree_ms < params.min_duration_ms and len(etape.photos) < params.min_photos
        )
        if est_micro:
            tampon.append(etape)
        else:
            vider_le_tampon()
            resultat.append((etape, StageKind.SEJOUR))

    vider_le_tampon()
    return resultat


def _figer(groupes: list[_Groupe]) -> list[Stage]:
    """Numérote les étapes une fois toutes les fusions faites."""
    return [etape.figer(rang, nature) for rang, (etape, nature) in enumerate(groupes)]


def recoller_les_homonymes(etapes: Sequence[Stage]) -> list[Stage]:
    """Deux étapes voisines qui portent le même nom sont la même étape.

    Règle mécanique, à appliquer après un renommage : si le calcul, interrogé
    sur deux rectangles distincts, rend deux fois « Slieve League », c'est que
    les deux étapes désignent le même lieu. Aucun jugement là-dedans — deux
    noms identiques ne se discutent pas.

    Elle sert surtout après une scission trop zélée, où le modèle a coupé un
    chapitre que la base rebaptise ensuite d'un seul nom.

    Une étape sans nom ne se recolle jamais : l'absence de nom n'est pas une
    ressemblance, et deux inconnues ne sont pas la même.
    """
    resultat: list[Stage] = []

    for etape in etapes:
        precedente = resultat[-1] if resultat else None
        if (
            precedente is not None
            and etape.name is not None
            and precedente.name == etape.name
        ):
            resultat[-1] = Stage(
                rank=precedente.rank,
                start_at=min(precedente.start_at, etape.start_at),
                end_at=max(precedente.end_at, etape.end_at),
                photo_ids=precedente.photo_ids + etape.photo_ids,
                # Une réunion contenant un séjour est un séjour : seule une
                # suite de transits reste un transit.
                kind=(
                    StageKind.TRANSIT
                    if precedente.kind is StageKind.TRANSIT
                    and etape.kind is StageKind.TRANSIT
                    else StageKind.SEJOUR
                ),
                name=etape.name,
            )
        else:
            resultat.append(dataclasses.replace(etape, rank=len(resultat)))

    return resultat
