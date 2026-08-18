from pathlib import Path

import pytest

from album import lieux
from album.types import LatLon, Lieu

LISBONNE = Lieu(nom="Lisboa", pos=LatLon(38.7223, -9.1393), notoriete=120, categorie="PPLC")
SINTRA = Lieu(nom="Sintra", pos=LatLon(38.8029, -9.3817), notoriete=45, categorie="PPL")
HAMEAU = Lieu(nom="São Pedro de Penaferrim", pos=LatLon(38.7900, -9.3700),
              notoriete=0, categorie="PPL")
PORTO = Lieu(nom="Porto", pos=LatLon(41.1579, -8.6291), notoriete=90, categorie="PPLA")


@pytest.fixture
def base(tmp_path: Path) -> lieux.BaseLieux:
    chemin = tmp_path / "lieux.sqlite"
    lieux.construire(chemin, [LISBONNE, SINTRA, HAMEAU, PORTO])
    base = lieux.BaseLieux(chemin)
    yield base
    base.fermer()


def test_construire_compte_les_entrees(tmp_path: Path):
    assert lieux.construire(tmp_path / "l.sqlite", [LISBONNE, PORTO]) == 2


def test_l_emprise_rend_les_lieux_qu_elle_contient(base: lieux.BaseLieux):
    trouves = base.dans_emprise(LatLon(38.7, -9.4), LatLon(38.9, -9.1), marge_km=0.0)
    noms = {lieu.nom for lieu in trouves}
    assert "Sintra" in noms
    assert "São Pedro de Penaferrim" in noms
    assert "Porto" not in noms


def test_la_marge_elargit_l_emprise(base: lieux.BaseLieux):
    # Emprise réduite à un point sur Lisbonne : sans marge, rien autour.
    point = LatLon(38.7223, -9.1393)
    assert len(base.dans_emprise(point, point, marge_km=0.0)) == 1
    assert len(base.dans_emprise(point, point, marge_km=40.0)) >= 2


def test_les_lieux_sortent_avec_leur_notoriete(base: lieux.BaseLieux):
    point = LatLon(38.7223, -9.1393)
    lisboa = base.dans_emprise(point, point, marge_km=0.0)[0]
    assert lisboa.notoriete == 120
    assert lisboa.categorie == "PPLC"


def test_une_emprise_vide_ne_rend_rien(base: lieux.BaseLieux):
    assert base.dans_emprise(LatLon(0.5, 0.5), LatLon(0.6, 0.6), marge_km=1.0) == []


def test_l_ordre_de_sortie_est_deterministe(base: lieux.BaseLieux):
    emprise = (LatLon(38.0, -10.0), LatLon(42.0, -8.0))
    premier = base.dans_emprise(*emprise, marge_km=0.0)
    second = base.dans_emprise(*emprise, marge_km=0.0)
    assert premier == second


def test_le_retrecissement_en_longitude_elargit_la_fenetre(tmp_path: Path):
    # À 70° de latitude, un degré de longitude ne vaut plus que 38 km. Sans
    # division par le cosinus, la marge serait trois fois trop étroite et ce
    # voisin resterait hors de la fenêtre.
    chemin = tmp_path / "nord.sqlite"
    lieux.construire(chemin, [
        Lieu(nom="Ancrage", pos=LatLon(70.0, 0.0), notoriete=1, categorie="PPL"),
        Lieu(nom="Voisin", pos=LatLon(70.0, 0.7), notoriete=1, categorie="PPL"),
    ])
    base = lieux.BaseLieux(chemin)
    try:
        point = LatLon(70.0, 0.0)
        trouves = {lieu.nom for lieu in base.dans_emprise(point, point, marge_km=40.0)}
        assert trouves == {"Ancrage", "Voisin"}
    finally:
        base.fermer()


def test_le_tri_ne_suit_pas_l_ordre_d_insertion(tmp_path: Path):
    # Sans ORDER BY, SQLite rendrait l'ordre d'insertion. Le nommage doit
    # recevoir les candidats du plus notoire au moins notoire.
    chemin = tmp_path / "ordre.sqlite"
    lieux.construire(chemin, [
        Lieu(nom="Faible", pos=LatLon(10.0, 10.0), notoriete=1, categorie="PPL"),
        Lieu(nom="Fort", pos=LatLon(10.1, 10.0), notoriete=100, categorie="PPL"),
        Lieu(nom="Moyen", pos=LatLon(10.2, 10.0), notoriete=50, categorie="PPL"),
    ])
    base = lieux.BaseLieux(chemin)
    try:
        trouves = base.dans_emprise(LatLon(9.0, 9.0), LatLon(11.0, 11.0), marge_km=0.0)
        assert [lieu.nom for lieu in trouves] == ["Fort", "Moyen", "Faible"]
    finally:
        base.fermer()


def test_ouvrir_une_base_absente_est_une_erreur(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        lieux.BaseLieux(tmp_path / "jamais-construite.sqlite")


def test_reconstruire_ecrase_l_ancienne_base(tmp_path: Path):
    chemin = tmp_path / "l.sqlite"
    lieux.construire(chemin, [LISBONNE, PORTO])
    assert lieux.construire(chemin, [SINTRA]) == 1
    base = lieux.BaseLieux(chemin)
    try:
        tous = base.dans_emprise(LatLon(-90, -180), LatLon(90, 180), marge_km=0.0)
        assert [lieu.nom for lieu in tous] == ["Sintra"]
    finally:
        base.fermer()


# --- Construction de la base : ce qu'on n'importe pas ------------------------


def _outil():
    """Charge outils/construire_lieux.py, qui n'est pas dans le paquet."""
    import importlib.util

    chemin = Path(__file__).resolve().parent.parent / "outils" / "construire_lieux.py"
    spec = importlib.util.spec_from_file_location("construire_lieux", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ligne(identifiant, nom, classe, code):
    """Une ligne de dump GeoNames : 19 colonnes séparées par des tabulations."""
    colonnes = [""] * 19
    colonnes[0] = str(identifiant)
    colonnes[1] = nom
    colonnes[4] = "53.34"
    colonnes[5] = "-6.26"
    colonnes[6] = classe
    colonnes[7] = code
    return "\t".join(colonnes)


def test_les_lieux_commerciaux_ne_sont_pas_importes(tmp_path: Path):
    # Près de 14 000 hôtels pour l'Irlande et la France seules. Un hôtel
    # voisin d'un monument couvre exactement les mêmes photos que lui, et on
    # ne titre pas un chapitre d'album du nom de l'hôtel où l'on a dormi.
    outil = _outil()
    dump = tmp_path / "dump.txt"
    dump.write_text(
        "\n".join(
            [
                _ligne(1, "Kilmainham Gaol", "S", "MUS"),
                _ligne(2, "Hilton Dublin", "S", "HTL"),
                _ligne(3, "Temple Bar food Market", "S", "MKT"),
                _ligne(4, "Trinity College", "S", "SCHC"),
                _ligne(5, "Parking central", "S", "PKLT"),
            ]
        ),
        encoding="utf-8",
    )

    retenus = [lieu.nom for lieu in outil.lire_le_dump(dump, {"S"}, {})]

    assert retenus == ["Kilmainham Gaol", "Trinity College"]
