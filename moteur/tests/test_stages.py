from album.params import HEURE_MS, JOUR_MS, PARAMS_DEFAUT
from album.stages import decouper, recoller_les_homonymes
from album.types import PhotoMeta, Stage, StageKind

LISBONNE = (38.7223, -9.1393)
EVORA = (38.5714, -7.9135)
PORTO = (41.1579, -8.6291)


def bloc(prefixe: str, lieu: tuple[float, float], nombre: int, debut: int, pas: int = HEURE_MS):
    """Un paquet de photos au même endroit, régulièrement espacées."""
    lat, lon = lieu
    return [
        PhotoMeta(
            id=f"{prefixe}-{i:03d}.jpg",
            chemin=f"/tmp/{prefixe}-{i:03d}.jpg",
            taken_at=debut + i * pas,
            lat=lat + i * 0.0001,
            lon=lon,
            width=4000,
            height=3000,
        )
        for i in range(nombre)
    ]


def route(debut: int, nombre: int):
    """Des points isolés le long d'une route, chacun loin du précédent."""
    return [
        PhotoMeta(
            id=f"route-{i}.jpg", chemin=f"/tmp/route-{i}.jpg",
            taken_at=debut + i * HEURE_MS,
            lat=38.72 + i * 0.5, lon=-9.13 + i * 0.2,
            width=4000, height=3000,
        )
        for i in range(nombre)
    ]


def test_un_seul_lieu_donne_une_seule_etape():
    etapes = decouper(bloc("lisbonne", LISBONNE, 40, 0), PARAMS_DEFAUT)
    assert len(etapes) == 1
    assert etapes[0].kind is StageKind.SEJOUR
    assert len(etapes[0].photo_ids) == 40


def test_le_temps_ne_coupe_pas():
    # Deux jours au même endroit, avec une nuit de 14 h sans photo.
    photos = bloc("j1", LISBONNE, 10, 0) + bloc("j2", LISBONNE, 10, 24 * HEURE_MS)
    assert len(decouper(photos, PARAMS_DEFAUT)) == 1


def test_deux_lieux_eloignes_donnent_deux_etapes():
    photos = bloc("lisbonne", LISBONNE, 20, 0) + bloc("porto", PORTO, 20, 2 * JOUR_MS)
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert len(etapes) == 2
    assert [e.rank for e in etapes] == [0, 1]


def test_le_retour_au_meme_lieu_forme_une_seconde_etape():
    photos = (
        bloc("aller", LISBONNE, 20, 0)
        + bloc("evora", EVORA, 20, 2 * JOUR_MS)
        + bloc("retour", LISBONNE, 20, 4 * JOUR_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert len(etapes) == 3
    assert etapes[0].photo_ids[0].startswith("aller")
    assert etapes[2].photo_ids[0].startswith("retour")


def test_une_journee_de_route_se_consolide_en_transit():
    photos = (
        bloc("lisbonne", LISBONNE, 20, 0)
        + route(2 * JOUR_MS, 4)
        + bloc("porto", PORTO, 20, 3 * JOUR_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert [e.kind for e in etapes] == [
        StageKind.SEJOUR, StageKind.TRANSIT, StageKind.SEJOUR
    ]


def test_les_rangs_sont_consecutifs_apres_consolidation():
    photos = (
        bloc("lisbonne", LISBONNE, 20, 0)
        + route(2 * JOUR_MS, 4)
        + bloc("porto", PORTO, 20, 3 * JOUR_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert [e.rank for e in etapes] == list(range(len(etapes)))


def test_les_photos_sans_gps_sont_exclues():
    photos = bloc("lisbonne", LISBONNE, 10, 0) + [
        PhotoMeta(id="capture.png", chemin="/tmp/capture.png", taken_at=HEURE_MS,
                  lat=None, lon=None, width=1170, height=2532)
    ]
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert "capture.png" not in etapes[0].photo_ids
    assert len(etapes[0].photo_ids) == 10


def test_aucune_photo_ne_donne_aucune_etape():
    assert decouper([], PARAMS_DEFAUT) == []


def test_les_bornes_encadrent_les_photos():
    etape = decouper(bloc("lisbonne", LISBONNE, 20, 1000), PARAMS_DEFAUT)[0]
    assert etape.start_at == 1000
    assert etape.end_at == 1000 + 19 * HEURE_MS


def test_toute_photo_geolocalisee_tombe_dans_exactement_une_etape():
    photos = (
        bloc("aller", LISBONNE, 20, 0)
        + bloc("evora", EVORA, 20, 2 * JOUR_MS)
        + bloc("retour", LISBONNE, 20, 4 * JOUR_MS)
    )
    places = [pid for e in decouper(photos, PARAMS_DEFAUT) for pid in e.photo_ids]
    assert sorted(places) == sorted(p.id for p in photos)
    assert len(places) == len(set(places))


def test_les_etapes_n_ont_pas_encore_de_nom():
    # Le nommage est une passe distincte (tâche 7).
    etape = decouper(bloc("lisbonne", LISBONNE, 20, 0), PARAMS_DEFAUT)[0]
    assert etape.name is None


# --- Aides communes --------------------------------------------------------

SECONDE_MS = 1000
AILLEURS = (38.9000, -9.1393)  # ~20 km au nord de Lisbonne


# --- Ce que le découpage ne fait pas ----------------------------------------


def test_un_detour_bref_reste_une_etape_distincte():
    # Le découpage ne recolle rien : un aller-retour hors du seuil produit
    # trois étapes, et c'est au modèle de dire si elles n'en font qu'une —
    # lui seul voit qu'il s'agit d'une randonnée, ou que le réseau était
    # faible. Voir `recit.proposition`.
    photos = (
        bloc("matin", LISBONNE, 20, 0)
        + bloc("detour", AILLEURS, 2, 20 * HEURE_MS, pas=SECONDE_MS)
        + bloc("soir", LISBONNE, 20, 21 * HEURE_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert [e.kind for e in etapes] == [
        StageKind.SEJOUR,
        StageKind.TRANSIT,
        StageKind.SEJOUR,
    ]
    assert [e.rank for e in etapes] == [0, 1, 2]


def test_un_transit_entre_deux_lieux_distincts_reste_un_transit():
    photos = (
        bloc("lisbonne", LISBONNE, 20, 0)
        + bloc("route", EVORA, 2, 20 * HEURE_MS, pas=SECONDE_MS)
        + bloc("porto", PORTO, 20, 21 * HEURE_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)
    assert [e.kind for e in etapes] == [
        StageKind.SEJOUR,
        StageKind.TRANSIT,
        StageKind.SEJOUR,
    ]


# --- Recollage des homonymes ------------------------------------------------


def etape(rang, nom, debut, photos, nature=StageKind.SEJOUR):
    return Stage(
        rank=rang,
        start_at=debut,
        end_at=debut + HEURE_MS,
        photo_ids=tuple(photos),
        kind=nature,
        name=nom,
    )


def test_deux_voisines_de_meme_nom_se_recollent():
    depart = [
        etape(0, "Slieve League", 0, ["a.jpg"]),
        etape(1, "Slieve League", HEURE_MS, ["b.jpg"]),
        etape(2, "Dublin", 2 * HEURE_MS, ["c.jpg"]),
    ]
    recollees = recoller_les_homonymes(depart)

    assert [e.name for e in recollees] == ["Slieve League", "Dublin"]
    assert recollees[0].photo_ids == ("a.jpg", "b.jpg")
    assert [e.rank for e in recollees] == [0, 1]


def test_une_chaine_de_meme_nom_se_replie_entierement():
    depart = [etape(i, "Sintra", i * HEURE_MS, [f"{i}.jpg"]) for i in range(4)]
    recollees = recoller_les_homonymes(depart)
    assert len(recollees) == 1
    assert recollees[0].photo_ids == ("0.jpg", "1.jpg", "2.jpg", "3.jpg")


def test_deux_etapes_de_meme_nom_non_voisines_ne_se_recollent_pas():
    # Un retour au même endroit après être allé ailleurs reste deux étapes.
    depart = [
        etape(0, "Lisboa", 0, ["a.jpg"]),
        etape(1, "Porto", HEURE_MS, ["b.jpg"]),
        etape(2, "Lisboa", 2 * HEURE_MS, ["c.jpg"]),
    ]
    assert len(recoller_les_homonymes(depart)) == 3


def test_deux_etapes_sans_nom_ne_se_recollent_pas():
    # L'absence de nom n'est pas une ressemblance.
    depart = [etape(0, None, 0, ["a.jpg"]), etape(1, None, HEURE_MS, ["b.jpg"])]
    assert len(recoller_les_homonymes(depart)) == 2


def test_le_recollage_conserve_les_bornes_extremes():
    depart = [
        etape(0, "Sintra", 10 * HEURE_MS, ["a.jpg"]),
        etape(1, "Sintra", 20 * HEURE_MS, ["b.jpg"]),
    ]
    recollee = recoller_les_homonymes(depart)[0]
    assert recollee.start_at == 10 * HEURE_MS
    assert recollee.end_at == 21 * HEURE_MS


def test_un_transit_recolle_a_un_sejour_devient_un_sejour():
    depart = [
        etape(0, "Sintra", 0, ["a.jpg"], StageKind.TRANSIT),
        etape(1, "Sintra", HEURE_MS, ["b.jpg"], StageKind.SEJOUR),
    ]
    assert recoller_les_homonymes(depart)[0].kind is StageKind.SEJOUR


def test_deux_transits_de_meme_nom_restent_un_transit():
    depart = [
        etape(0, "Route", 0, ["a.jpg"], StageKind.TRANSIT),
        etape(1, "Route", HEURE_MS, ["b.jpg"], StageKind.TRANSIT),
    ]
    assert recoller_les_homonymes(depart)[0].kind is StageKind.TRANSIT


def test_aucune_photo_ne_se_perd_au_recollage():
    depart = [etape(i, "Sintra", i * HEURE_MS, [f"{i}.jpg"]) for i in range(5)]
    avant = [pid for e in depart for pid in e.photo_ids]
    apres = [pid for e in recoller_les_homonymes(depart) for pid in e.photo_ids]
    assert apres == avant


# --- Second régime : les dossiers sans aucune position ----------------------


def sans_position(prefixe: str, nombre: int, debut: int, pas: int = HEURE_MS):
    """Des photos datées mais jamais situées — un appareil sans géoloc.

    Mesuré sur un vrai dossier : 185 photos prises au Vietnam, pas un
    fichier ne portait de coordonnées.
    """
    return [
        PhotoMeta(
            id=f"{prefixe}-{i:03d}.jpg",
            chemin=f"/tmp/{prefixe}-{i:03d}.jpg",
            taken_at=debut + i * pas,
            lat=None,
            lon=None,
            width=4000,
            height=3000,
        )
        for i in range(nombre)
    ]


def test_un_dossier_sans_aucune_position_donne_quand_meme_des_etapes():
    # Rendre zéro étape pour un voyage de huit jours serait un piège.
    photos = sans_position("j1", 5, 0) + sans_position("j2", 4, JOUR_MS)
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert len(etapes) == 2
    assert etapes[0].photo_ids == tuple(f"j1-{i:03d}.jpg" for i in range(5))
    assert etapes[1].photo_ids == tuple(f"j2-{i:03d}.jpg" for i in range(4))


def test_un_long_silence_ouvre_une_etape_faute_de_mieux():
    # Sept heures de trou, au-delà du seuil de six.
    photos = sans_position("a", 3, 0) + sans_position("b", 3, 9 * HEURE_MS)
    assert len(decouper(photos, PARAMS_DEFAUT)) == 2


def test_un_silence_court_ne_coupe_pas():
    # Cinq heures : une longue pause déjeuner n'est pas une nouvelle étape.
    photos = sans_position("a", 3, 0) + sans_position("b", 3, 7 * HEURE_MS)
    assert len(decouper(photos, PARAMS_DEFAUT)) == 1


def test_le_temps_ne_coupe_rien_quand_les_photos_sont_situees():
    # Le second régime ne doit jamais contaminer le premier : une nuit
    # d'hôtel au même endroit n'ouvre pas d'étape, c'est la règle d'origine.
    photos = bloc("nuit", LISBONNE, 4, 0, pas=12 * HEURE_MS)
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert len(etapes) == 1


def test_une_seule_photo_situee_suffit_a_garder_le_premier_regime():
    # Le régime se choisit sur la présence d'une position, pas sur une
    # majorité : sinon un dossier à moitié situé changerait de règle.
    photos = bloc("situee", LISBONNE, 1, 0) + sans_position("sans", 5, JOUR_MS)
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert len(etapes) == 1
    assert etapes[0].photo_ids == ("situee-000.jpg",)


def test_sans_position_aucune_etape_n_est_dite_transit():
    # Sans coordonnées, rien ne dit qu'on a bougé : une longue route et une
    # grasse matinée laissent le même trou. C'est au modèle de trancher.
    photos = sans_position("seule", 1, 0) + sans_position("apres", 8, JOUR_MS)
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert [e.kind for e in etapes] == [StageKind.SEJOUR, StageKind.SEJOUR]


def test_les_etapes_sans_position_sont_numerotees_dans_l_ordre():
    photos = (
        sans_position("c", 2, 2 * JOUR_MS)
        + sans_position("a", 2, 0)
        + sans_position("b", 2, JOUR_MS)
    )
    etapes = decouper(photos, PARAMS_DEFAUT)

    assert [e.rank for e in etapes] == [0, 1, 2]
    assert [e.photo_ids[0][0] for e in etapes] == ["a", "b", "c"]
