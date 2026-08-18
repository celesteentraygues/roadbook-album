import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from album import exif


def test_analyser_une_date_est_lue_en_utc():
    # L'EXIF porte une heure locale sans fuseau. On la lit comme si elle était
    # en UTC : le découpage ne compare que des durées à l'intérieur d'un même
    # voyage, ce qui le met à l'abri des sauts d'une heure au passage d'un
    # fuseau (spec §9).
    #
    # Le test relit le résultat plutôt que de comparer à une constante
    # calculée à la main : il échouerait si la date était interprétée dans le
    # fuseau de la machine, ce qui est le défaut qu'on veut attraper.
    millisecondes = exif.analyser_date("2026:05:12 14:32:01")
    assert millisecondes is not None
    relu = datetime.fromtimestamp(millisecondes / 1000, timezone.utc)
    assert relu == datetime(2026, 5, 12, 14, 32, 1, tzinfo=timezone.utc)


def test_une_heure_d_ecart_fait_bien_une_heure():
    avant = exif.analyser_date("2026:05:12 14:00:00")
    apres = exif.analyser_date("2026:05:12 15:00:00")
    assert apres - avant == 3_600_000


def test_analyser_une_date_absente_ou_illisible():
    assert exif.analyser_date(None) is None
    assert exif.analyser_date("") is None
    assert exif.analyser_date("pas une date") is None
    assert exif.analyser_date("0000:00:00 00:00:00") is None


def test_depuis_lignes_construit_les_photos():
    photos = exif.depuis_lignes([
        {
            "SourceFile": "/voyage/IMG_001.jpg",
            "DateTimeOriginal": "2026:05:12 14:32:01",
            "GPSLatitude": 38.7223,
            "GPSLongitude": -9.1393,
            "ImageWidth": 4032,
            "ImageHeight": 3024,
        }
    ])
    assert len(photos) == 1
    assert photos[0].id == "IMG_001.jpg"
    assert photos[0].chemin == "/voyage/IMG_001.jpg"
    assert photos[0].lat == pytest.approx(38.7223)
    assert photos[0].width == 4032


def test_depuis_lignes_ecarte_les_fichiers_sans_date():
    photos = exif.depuis_lignes([
        {"SourceFile": "/voyage/sans-date.jpg", "GPSLatitude": 38.0, "GPSLongitude": -9.0},
    ])
    assert photos == []


def test_depuis_lignes_garde_les_photos_sans_gps():
    # Les écarter est le travail du noyau, pas du lecteur : on veut pouvoir
    # compter combien il y en avait.
    photos = exif.depuis_lignes([
        {"SourceFile": "/voyage/a.jpg", "DateTimeOriginal": "2026:05:12 14:32:01"},
    ])
    assert len(photos) == 1
    assert photos[0].lat is None and photos[0].lon is None


def test_depuis_lignes_tolere_les_dimensions_manquantes():
    photos = exif.depuis_lignes([
        {"SourceFile": "/voyage/a.jpg", "DateTimeOriginal": "2026:05:12 14:32:01"},
    ])
    assert photos[0].width == 0 and photos[0].height == 0


def test_depuis_lignes_ordonne_par_date_puis_identifiant():
    photos = exif.depuis_lignes([
        {"SourceFile": "/v/c.jpg", "DateTimeOriginal": "2026:05:12 14:32:01"},
        {"SourceFile": "/v/a.jpg", "DateTimeOriginal": "2026:05:12 14:32:01"},
        {"SourceFile": "/v/b.jpg", "DateTimeOriginal": "2026:05:12 10:00:00"},
    ])
    assert [p.id for p in photos] == ["b.jpg", "a.jpg", "c.jpg"]


def test_depuis_lignes_ignore_une_entree_sans_chemin():
    assert exif.depuis_lignes([{"DateTimeOriginal": "2026:05:12 14:32:01"}]) == []


# --- Doublons bruts ----------------------------------------------------------


def _photo(identifiant, instant="2026:05:12 14:32:01", lat=38.72, lon=-9.14):
    return exif.depuis_lignes([
        {
            "SourceFile": f"/v/{identifiant}",
            "DateTimeOriginal": instant,
            "GPSLatitude": lat,
            "GPSLongitude": lon,
        }
    ])[0]


def test_un_brut_avec_jumeau_jpeg_est_ecarte():
    # Même seconde, même position : ce n'est pas une seconde photo, c'est le
    # même déclenchement enregistré deux fois par l'appareil.
    jpeg = _photo("a.jpg")
    brut = _photo("a.RAW-02.ORIGINAL.dng")
    assert exif.ecarter_les_doublons_bruts([jpeg, brut]) == [jpeg]


def test_un_brut_est_ecarte_malgre_l_arrondi_different_du_gps():
    # Mesuré sur un vrai dossier : le JPEG arrondit ses coordonnées, le brut
    # garde toute la précision — 54.6533972 contre 54.6533978. Une
    # comparaison stricte ne les voit jamais comme la même prise.
    jpeg = _photo("a.jpg", lat=54.6533972222222, lon=-8.11123611111111)
    brut = _photo("a.dng", lat=54.6533978017167, lon=-8.11123659769722)
    assert exif.ecarter_les_doublons_bruts([jpeg, brut]) == [jpeg]


def test_un_brut_sans_jumeau_est_garde():
    # Rien ne prouve qu'il est en trop.
    seul = _photo("solo.dng")
    assert exif.ecarter_les_doublons_bruts([seul]) == [seul]


def test_deux_jpeg_a_la_meme_seconde_sont_tous_deux_gardes():
    # Le filtre ne vise que les bruts : deux vraies photos au même instant
    # — une rafale — restent deux photos.
    a = _photo("a.jpg")
    b = _photo("b.jpg")
    assert exif.ecarter_les_doublons_bruts([a, b]) == [a, b]


def test_un_brut_a_une_position_differente_n_est_pas_ecarte():
    jpeg = _photo("a.jpg", lat=38.72, lon=-9.14)
    brut = _photo("a.dng", lat=38.90, lon=-9.14)
    assert exif.ecarter_les_doublons_bruts([jpeg, brut]) == [jpeg, brut]


def test_l_arrondi_ne_confond_pas_deux_prises_a_quelques_centaines_de_metres():
    # Une rafale en voiture, ou deux personnes côte à côte, peuvent produire
    # deux prises à la même seconde et à quelques centaines de mètres l'une
    # de l'autre. Un arrondi trop large les prendrait pour la même photo et
    # jetterait le brut à tort — ~0,005° de latitude vaut environ 550 m.
    jpeg = _photo("a.jpg", lat=38.7200, lon=-9.1400)
    brut = _photo("b.dng", lat=38.7250, lon=-9.1400)
    assert exif.ecarter_les_doublons_bruts([jpeg, brut]) == [jpeg, brut]


def test_lire_dossier_applique_le_filtre_aux_bruts(monkeypatch):
    # Le point d'entrée réel doit filtrer, pas seulement la fonction pure.
    jpeg = _photo("a.jpg")
    brut = _photo("a.dng")

    class FauxResultat:
        stdout = "non vide"

    monkeypatch.setattr(exif.subprocess, "run", lambda *a, **k: FauxResultat())
    monkeypatch.setattr(exif.json, "loads", lambda _: [])
    monkeypatch.setattr(exif, "depuis_lignes", lambda _: [jpeg, brut])
    monkeypatch.setattr(Path, "is_dir", lambda self: True)

    assert exif.lire_dossier(Path("/dossier")) == [jpeg]


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool absent")
def test_lire_dossier_appelle_vraiment_exiftool(tmp_path: Path):
    # Un dossier sans image : la commande doit réussir et ne rien rendre.
    assert exif.lire_dossier(tmp_path) == []


def test_lire_dossier_refuse_un_chemin_inexistant(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        exif.lire_dossier(tmp_path / "nulle-part")
