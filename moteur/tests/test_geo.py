import pytest

from album import geo
from album.types import LatLon, PhotoMeta

PARIS = LatLon(48.8566, 2.3522)
LYON = LatLon(45.7640, 4.8357)


def photo(
    id: str = "x.jpg",
    taken_at: int = 0,
    lat: float | None = 48.8566,
    lon: float | None = 2.3522,
) -> PhotoMeta:
    return PhotoMeta(
        id=id, chemin=f"/tmp/{id}", taken_at=taken_at, lat=lat, lon=lon,
        width=4000, height=3000,
    )


def test_distance_paris_lyon():
    assert geo.distance_km(PARIS, LYON) == pytest.approx(392, abs=2)


def test_distance_nulle_avec_soi_meme():
    assert geo.distance_km(PARIS, PARIS) == pytest.approx(0, abs=1e-9)


def test_distance_symetrique():
    assert geo.distance_km(PARIS, LYON) == pytest.approx(geo.distance_km(LYON, PARIS))


def test_position_d_une_photo_geolocalisee():
    assert geo.position(photo()) == PARIS


def test_position_absente_sans_coordonnees():
    assert geo.position(photo(lat=None, lon=None)) is None


def test_position_rejette_null_island():
    # (0, 0) est la valeur par défaut de beaucoup d'appareils mal réglés.
    # La laisser passer fabriquerait une étape fantôme dans l'Atlantique.
    assert geo.position(photo(lat=0.0, lon=0.0)) is None


def test_position_rejette_les_coordonnees_hors_bornes():
    assert geo.position(photo(lat=91.0, lon=0.0)) is None
    assert geo.position(photo(lat=0.0, lon=181.0)) is None


def test_photos_situees_filtre_et_ordonne():
    resultat = geo.photos_situees([
        photo(id="tard.jpg", taken_at=200),
        photo(id="sans-gps.jpg", taken_at=100, lat=None, lon=None),
        photo(id="tot.jpg", taken_at=50),
    ])
    assert [p.photo.id for p in resultat] == ["tot.jpg", "tard.jpg"]


def test_photos_situees_departage_les_ex_aequo_par_identifiant():
    # L'ordre de lecture d'un dossier n'est garanti par rien.
    resultat = geo.photos_situees([
        photo(id="c.jpg", taken_at=100),
        photo(id="a.jpg", taken_at=100),
        photo(id="b.jpg", taken_at=100),
    ])
    assert [p.photo.id for p in resultat] == ["a.jpg", "b.jpg", "c.jpg"]


def test_centroide():
    assert geo.centroide([LatLon(0, 0), LatLon(10, 20)]) == LatLon(5, 10)


def test_centroide_refuse_un_ensemble_vide():
    with pytest.raises(ValueError):
        geo.centroide([])


def test_emprise_encadre_tous_les_points():
    points = [LatLon(48.0, 2.0), LatLon(49.0, 3.0), LatLon(48.5, 1.0)]
    sud_ouest, nord_est = geo.emprise(points)
    assert sud_ouest == LatLon(48.0, 1.0)
    assert nord_est == LatLon(49.0, 3.0)


def test_emprise_d_un_point_unique_est_degeneree():
    sud_ouest, nord_est = geo.emprise([PARIS])
    assert sud_ouest == nord_est == PARIS


def test_emprise_refuse_un_ensemble_vide():
    with pytest.raises(ValueError):
        geo.emprise([])
