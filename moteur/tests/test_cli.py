import json
from pathlib import Path

import pytest

from album import cli, lieux
from album.types import LatLon, Lieu
from album.params import HEURE_MS, JOUR_MS, PARAMS_DEFAUT, StageParams
from album.types import PhotoMeta

LISBONNE = (38.7223, -9.1393)
PORTO = (41.1579, -8.6291)


def bloc(prefixe: str, lieu: tuple[float, float], nombre: int, debut: int):
    lat, lon = lieu
    return [
        PhotoMeta(
            id=f"{prefixe}-{i:03d}.jpg",
            chemin=f"/v/{prefixe}-{i:03d}.jpg",
            taken_at=debut + i * HEURE_MS,
            lat=lat + i * 0.0001,
            lon=lon,
            width=4000,
            height=3000,
        )
        for i in range(nombre)
    ]


def voyage_deux_etapes():
    return bloc("lisbonne", LISBONNE, 30, 0) + bloc("porto", PORTO, 30, 3 * JOUR_MS)


def lecture_simulee(monkeypatch, photos):
    """Remplace la lecture du disque, et note le chemin reçu."""
    vus: list[Path] = []

    def fausse_lecture(dossier: Path):
        vus.append(dossier)
        return list(photos)

    monkeypatch.setattr(cli.exif, "lire_dossier", fausse_lecture)
    return vus


def test_depuis_un_dossier_transmet_le_chemin_puis_decoupe(monkeypatch):
    vus = lecture_simulee(monkeypatch, voyage_deux_etapes())

    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))

    assert vus == [Path("/photos/Portugal")]
    assert [len(e.photo_ids) for e in decoupage.etapes] == [30, 30]
    assert len(decoupage.photos) == 60


def test_depuis_un_dossier_honore_les_parametres(monkeypatch):
    # Une distance de rupture plus large que l'écart Lisbonne–Porto fond les
    # deux séjours en un seul : la preuve que les seuils passés arrivent
    # bien jusqu'au découpage.
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    large = StageParams(break_distance_km=500.0, min_duration_ms=0, min_photos=0)

    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"), large)

    assert len(decoupage.etapes) == 1
    assert len(decoupage.etapes[0].photo_ids) == 60


def test_photos_de_rend_les_photos_de_l_etape(monkeypatch):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))

    premiere = decoupage.photos_de(decoupage.etapes[0])

    assert [p.id for p in premiere] == list(decoupage.etapes[0].photo_ids)
    assert all(p.id.startswith("lisbonne") for p in premiere)


def test_les_photos_sans_position_sont_comptees_mais_pas_decoupees(monkeypatch):
    sans_gps = PhotoMeta(
        id="capture.png",
        chemin="/v/capture.png",
        taken_at=0,
        lat=None,
        lon=None,
        width=1080,
        height=2400,
    )
    lecture_simulee(monkeypatch, voyage_deux_etapes() + [sans_gps])

    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))

    assert len(decoupage.photos) == 61
    assert decoupage.sans_position == 1
    assert sum(len(e.photo_ids) for e in decoupage.etapes) == 60


def test_en_json_porte_les_parametres_les_bornes_et_l_emprise(monkeypatch):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))

    document = cli.en_json(decoupage, PARAMS_DEFAUT)

    assert document["parametres"]["distance_de_rupture_km"] == 15.0
    assert document["photos_lues"] == 60
    assert document["nombre_etapes"] == 2

    premiere = document["etapes"][0]
    assert premiere["rang"] == 0
    assert premiere["nature"] == "sejour"
    assert premiere["photos_totales"] == 30
    assert premiere["debut"] < premiere["fin"]
    # L'emprise encadre réellement les photos de l'étape.
    sud_ouest = premiere["emprise"]["sud_ouest"]
    nord_est = premiere["emprise"]["nord_est"]
    assert sud_ouest[0] <= LISBONNE[0] <= nord_est[0]
    assert sud_ouest[1] <= LISBONNE[1] <= nord_est[1]

    # Le document entier doit passer en JSON sans conversion supplémentaire.
    assert "lisbonne-000.jpg" in json.dumps(document, ensure_ascii=False)


def test_aucune_photo_donne_un_document_vide(monkeypatch):
    lecture_simulee(monkeypatch, [])
    decoupage = cli.depuis_un_dossier(Path("/photos/vide"))

    document = cli.en_json(decoupage, PARAMS_DEFAUT)

    assert document["nombre_etapes"] == 0
    assert document["etapes"] == []
    assert document["photos_lues"] == 0


def test_main_ecrit_le_json_et_rend_zero(monkeypatch, tmp_path: Path, capsys):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    sortie = tmp_path / "decoupage.json"

    code = cli.main(["/photos/Portugal", "--sortie", str(sortie)])

    assert code == 0
    document = json.loads(sortie.read_text(encoding="utf-8"))
    assert document["nombre_etapes"] == 2
    # Le résumé affiché situe et date chaque étape.
    affiche = capsys.readouterr().out
    assert "2 étapes" in affiche
    assert "38.72" in affiche


def test_main_sur_un_dossier_vide_n_affiche_aucune_etape(monkeypatch, capsys):
    lecture_simulee(monkeypatch, [])

    code = cli.main(["/photos/vide"])

    assert code == 0
    assert "0 étapes" in capsys.readouterr().out


def test_main_transmet_la_distance_de_rupture(monkeypatch, tmp_path: Path):
    # 500 km dépasse l'écart Lisbonne–Porto : les deux séjours fondent en un
    # seul. La preuve que l'option arrive jusqu'au découpage, et pas
    # seulement jusqu'au document.
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    sortie = tmp_path / "large.json"

    cli.main(["/photos/Portugal", "--distance", "500", "--sortie", str(sortie)])

    document = json.loads(sortie.read_text(encoding="utf-8"))
    assert document["parametres"]["distance_de_rupture_km"] == 500.0
    assert document["nombre_etapes"] == 1
    # Les deux autres seuils gardent leurs valeurs par défaut.
    assert document["parametres"]["photos_minimales"] == PARAMS_DEFAUT.min_photos


# --- Nommage ------------------------------------------------------------------


@pytest.fixture
def base(tmp_path: Path):
    chemin = tmp_path / "lieux.sqlite"
    lieux.construire(
        chemin,
        [
            Lieu(nom="Lisboa", pos=LatLon(*LISBONNE), notoriete=120, categorie="PPLC"),
            Lieu(nom="Porto", pos=LatLon(*PORTO), notoriete=90, categorie="PPLA"),
        ],
    )
    ouverte = lieux.BaseLieux(chemin)
    yield ouverte
    ouverte.fermer()


def test_sans_base_les_etapes_restent_sans_nom(monkeypatch):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))
    assert cli.nommer_les_etapes(decoupage, None) == [None, None]


def test_avec_une_base_chaque_etape_est_nommee(monkeypatch, base):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))
    assert [n.nom for n in cli.nommer_les_etapes(decoupage, base)] == ["Lisboa", "Porto"]






def test_le_json_porte_le_nom_de_chaque_etape(monkeypatch, base):
    lecture_simulee(monkeypatch, voyage_deux_etapes())
    decoupage = cli.depuis_un_dossier(Path("/photos/Portugal"))
    nommages = cli.nommer_les_etapes(decoupage, base)

    document = cli.en_json(decoupage, PARAMS_DEFAUT, nommages)

    assert [e["nom"] for e in document["etapes"]] == ["Lisboa", "Porto"]
