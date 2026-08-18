import dataclasses

import pytest

from album.params import HEURE_MS, JOUR_MS, PARAMS_DEFAUT, StageParams
from album.types import PhotoMeta, Stage, StageKind


def test_valeurs_de_depart_du_paragraphe_7():
    assert PARAMS_DEFAUT.break_distance_km == 15.0
    assert PARAMS_DEFAUT.min_duration_ms == 3 * HEURE_MS
    assert PARAMS_DEFAUT.min_photos == 5


def test_les_durees_usuelles():
    assert HEURE_MS == 3_600_000
    assert JOUR_MS == 86_400_000


def test_les_parametres_sont_immuables():
    params = StageParams(break_distance_km=1.0, min_duration_ms=1, min_photos=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        params.min_photos = 2  # type: ignore[misc]


def test_une_photo_peut_ne_pas_etre_geolocalisee():
    photo = PhotoMeta(
        id="x.jpg", chemin="/tmp/x.jpg", taken_at=0, lat=None, lon=None,
        width=4000, height=3000,
    )
    assert photo.lat is None


def test_une_etape_porte_son_rang_et_sa_nature():
    etape = Stage(
        rank=2, start_at=0, end_at=1000, photo_ids=("a.jpg",), kind=StageKind.SEJOUR,
    )
    assert etape.rank == 2
    assert etape.kind is StageKind.SEJOUR
    assert etape.name is None
