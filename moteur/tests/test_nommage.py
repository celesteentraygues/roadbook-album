import pytest

from album import geo
from album.nommage import NOMMAGE_DEFAUT, NommageParams, classer, nommer
from album.types import LatLon, Lieu

ROCHER = Lieu(nom="Mont-Saint-Michel", pos=LatLon(48.6360, -1.5115),
              notoriete=70, categorie="CSTL")
VILLAGE = Lieu(nom="Beauvoir", pos=LatLon(48.6000, -1.5100), notoriete=1, categorie="PPL")
SINTRA = Lieu(nom="Sintra", pos=LatLon(38.7980, -9.3900), notoriete=45, categorie="PPL")
HAMEAU = Lieu(nom="São Pedro", pos=LatLon(38.7900, -9.3700), notoriete=0, categorie="PPL")


def autour(centre: LatLon, nombre: int, rayon_deg: float = 0.001) -> list[LatLon]:
    """Un petit nuage de points serrés autour d'un centre."""
    return [
        LatLon(centre.lat + (i % 3) * rayon_deg, centre.lon + (i % 5) * rayon_deg)
        for i in range(nombre)
    ]


def test_le_lieu_notoire_gagne_meme_loin_du_centre():
    # 80 photos sur le rocher, 20 au village : tout point moyen tombe entre
    # les deux, mais c'est le rocher qui explique le plus de photos.
    positions = autour(ROCHER.pos, 80) + autour(VILLAGE.pos, 20)
    resultat = nommer(positions, [ROCHER, VILLAGE], NOMMAGE_DEFAUT)
    assert resultat.nom == "Mont-Saint-Michel"


def test_un_hameau_sans_photos_ne_nomme_rien():
    # Toutes les photos sont à Sintra ; le hameau voisin n'en explique aucune.
    positions = autour(SINTRA.pos, 40)
    resultat = nommer(positions, [SINTRA, HAMEAU], NOMMAGE_DEFAUT)
    assert resultat.nom == "Sintra"


def test_aucun_candidat_ne_donne_aucun_nom():
    resultat = nommer(autour(SINTRA.pos, 10), [], NOMMAGE_DEFAUT)
    assert resultat.nom is None
    assert resultat.couverture == 0


def test_un_candidat_trop_loin_ne_nomme_rien():
    loin = Lieu(nom="Ailleurs", pos=LatLon(10.0, 10.0), notoriete=99, categorie="PPL")
    resultat = nommer(autour(SINTRA.pos, 10), [loin], NOMMAGE_DEFAUT)
    assert resultat.nom is None


def test_la_part_minimale_ecarte_les_couvertures_faibles():
    # Le village n'explique que 5 photos sur 105 : sous le plancher.
    positions = autour(ROCHER.pos, 100) + autour(VILLAGE.pos, 5)
    params = NommageParams(rayon_couverture_km=0.5, part_minimale=0.2)
    candidats = classer(positions, [ROCHER, VILLAGE], params)
    assert [c.lieu.nom for c in candidats] == ["Mont-Saint-Michel"]


def test_classer_rend_la_couverture_et_la_part():
    positions = autour(SINTRA.pos, 20)
    candidats = classer(positions, [SINTRA], NommageParams(0.5, 0.0))
    assert candidats[0].couverture == 20
    assert candidats[0].part == pytest.approx(1.0)


def test_a_notoriete_egale_la_couverture_departage():
    a = Lieu(nom="A", pos=LatLon(38.7980, -9.3900), notoriete=10, categorie="PPL")
    b = Lieu(nom="B", pos=LatLon(38.8100, -9.3900), notoriete=10, categorie="PPL")
    # Rayon serré : « a » explique ses 30 photos, « b » ses 10.
    positions = autour(a.pos, 30) + autour(b.pos, 10)
    assert nommer(positions, [a, b], NommageParams(0.5, 0.0)).nom == "A"


def test_la_couverture_departage_avant_le_nom():
    # Notoriété identique, noms dans l'ordre inverse de la couverture :
    # seul un tri qui regarde la couverture rend « Zeta » en premier.
    proche = Lieu(nom="Zeta", pos=LatLon(38.7980, -9.3900), notoriete=10, categorie="PPL")
    loin = Lieu(nom="Alpha", pos=LatLon(38.8100, -9.3900), notoriete=10, categorie="PPL")
    positions = autour(proche.pos, 30) + autour(loin.pos, 5)
    candidats = classer(positions, [loin, proche], NommageParams(0.5, 0.0))
    assert [c.lieu.nom for c in candidats] == ["Zeta", "Alpha"]


def test_le_nommage_est_deterministe_a_egalite_parfaite():
    # Deux lieux identiques en tout sauf le nom : l'ordre alphabétique tranche.
    a = Lieu(nom="Alpha", pos=LatLon(38.7980, -9.3900), notoriete=5, categorie="PPL")
    b = Lieu(nom="Beta", pos=LatLon(38.7980, -9.3900), notoriete=5, categorie="PPL")
    positions = autour(a.pos, 20)
    assert nommer(positions, [a, b], NOMMAGE_DEFAUT).nom == "Alpha"
    assert nommer(positions, [b, a], NOMMAGE_DEFAUT).nom == "Alpha"




def test_la_portee_est_inclusive():
    # Une photo pile à la distance limite compte. Le rayon est calculé ici
    # même, pour que la frontière soit exacte au flottant près : sans quoi
    # « <= » et « < » se vaudraient et le seuil ne serait prouvé par rien.
    photo = LatLon(38.8000, -9.3900)
    pile = Lieu(nom="Pile", pos=LatLon(38.8045, -9.3900), notoriete=10, categorie="PPL")
    rayon = geo.distance_km(photo, pile.pos)
    candidats = classer([photo], [pile], NommageParams(rayon, 0.0))
    assert [c.lieu.nom for c in candidats] == ["Pile"]


def test_un_lieu_sans_photo_est_ecarte_meme_sans_plancher():
    # Avec un plancher nul, « part >= part_minimale » laisserait passer un
    # lieu qui n'explique aucune photo. C'est le garde « couverture > 0 »
    # qui l'écarte, et lui seul.
    loin = Lieu(nom="Ailleurs", pos=LatLon(10.0, 10.0), notoriete=99, categorie="PPL")
    assert classer(autour(SINTRA.pos, 10), [loin], NommageParams(0.5, 0.0)) == []




def test_aucune_position_est_une_erreur():
    with pytest.raises(ValueError):
        nommer([], [SINTRA], NOMMAGE_DEFAUT)
