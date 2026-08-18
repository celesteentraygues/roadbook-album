
import dataclasses

import json

import pytest
from pydantic import ValidationError

from album.erreurs import AppelRate

from album import recit
from album.types import PhotoMeta, Stage, StageKind

HEURE_MS = 3_600_000

ETAPE = Stage(rank=0, start_at=0, end_at=48 * HEURE_MS,
              photo_ids=("a.jpg", "b.jpg", "c.jpg"), kind=StageKind.SEJOUR,
              name="Sintra")


# --- Métadonnées textuelles des photos --------------------------------------


def _photo(identifiant, instant, largeur=4000, hauteur=3000, lat=38.8, lon=-9.4):
    return PhotoMeta(
        id=identifiant, chemin=f"/v/{identifiant}", taken_at=instant,
        lat=lat, lon=lon, width=largeur, height=hauteur,
    )


def test_une_photo_est_decrite_par_sa_date_son_heure_et_son_cadrage():
    photo = _photo("a.jpg", 12 * 3_600_000 + 30 * 60_000)
    texte = recit.decrire_une_photo(photo)
    assert "01/01/1970" in texte
    assert "12h30" in texte
    assert "paysage" in texte
    assert "4000×3000" in texte


def test_la_date_complete_distingue_deux_jours_a_la_meme_heure():
    # Une étape s'étend parfois sur plusieurs jours : deux photos à « 14h32 »
    # à un jour d'écart ne sont pas la même heure du voyage.
    premier_jour = recit.decrire_une_photo(_photo("a.jpg", 14 * 3_600_000))
    second_jour = recit.decrire_une_photo(_photo("b.jpg", 24 * 3_600_000 + 14 * 3_600_000))
    assert premier_jour != second_jour
    assert "01/01/1970" in premier_jour
    assert "02/01/1970" in second_jour


def test_la_position_gps_est_donnee_quand_elle_existe():
    # Deux endroits peuvent se voir sur les photos sans qu'un nom les
    # distingue : la position situe la photo à l'intérieur même de l'étape.
    photo = _photo("a.jpg", 0, lat=53.34611, lon=-6.26139)
    assert "53.34611" in recit.decrire_une_photo(photo)
    assert "-6.26139" in recit.decrire_une_photo(photo)


def test_le_cadrage_distingue_portrait_paysage_et_carre():
    assert "portrait" in recit.decrire_une_photo(_photo("p.jpg", 0, 3000, 4000))
    assert "paysage" in recit.decrire_une_photo(_photo("l.jpg", 0, 4000, 3000))
    assert "carré" in recit.decrire_une_photo(_photo("c.jpg", 0, 3000, 3000))


def test_l_ecart_avec_la_precedente_signale_une_rafale():
    # Une rafale ne se voit pas sur une image seule : deux prises du même
    # sujet à une seconde d'écart se ressemblent autant que deux bonnes.
    premiere = _photo("a.jpg", 0)
    rafale = _photo("b.jpg", 1000)
    assert "même seconde" in recit.decrire_une_photo(rafale, premiere)


def test_un_ecart_de_quelques_minutes_est_signale():
    premiere = _photo("a.jpg", 0)
    dix_minutes_apres = _photo("c.jpg", 600_000)
    assert "10 min après la précédente" in recit.decrire_une_photo(dix_minutes_apres, premiere)


def test_un_tres_grand_ecart_n_est_pas_signale_par_ce_champ():
    # Au-delà d'une heure, la date et l'heure complètes situent déjà l'écart :
    # pas besoin d'un champ dédié pour un changement de journée.
    premiere = _photo("a.jpg", 0)
    beaucoup_plus_tard = _photo("z.jpg", 2 * 3_600_000)
    assert "après la précédente" not in recit.decrire_une_photo(beaucoup_plus_tard, premiere)


def test_une_photo_sans_position_le_dit():
    sans = PhotoMeta(id="x.png", chemin="/x.png", taken_at=0, lat=None, lon=None,
                     width=1080, height=2400)
    assert "sans position" in recit.decrire_une_photo(sans)


def test_le_contenu_annonce_les_metadonnees_avant_chaque_image():
    photos = [_photo("a.jpg", 0), _photo("b.jpg", 2000, 3000, 4000)]
    contenu = recit.construire_contenu(ETAPE, photos, [("a.jpg", "AAAA"), ("b.jpg", "BBBB")])
    annonces = [b["text"] for b in contenu if b["type"] == "input_text"]
    assert any("[[a.jpg]] 01/01/1970 00h00, paysage" in a for a in annonces)
    assert any("portrait" in a and "b.jpg" in a for a in annonces)


def test_l_identifiant_est_encadre_de_doubles_crochets_sans_le_mot_photo():
    # Mesuré au premier vrai passage : le modèle a rendu des identifiants
    # préfixés par « Photo », copiés depuis l'ancienne annonce « Photo x.jpg
    # — métadonnées : ». Les crochets lèvent l'ambiguïté.
    photos = [_photo("a.jpg", 0)]
    contenu = recit.construire_contenu(ETAPE, photos, [("a.jpg", "AAAA")])
    annonces = [b["text"] for b in contenu if b["type"] == "input_text"]
    assert any(a.startswith("[[a.jpg]]") for a in annonces)
    assert not any(a.startswith("Photo ") for a in annonces)


def test_l_entete_resume_les_cadrages_de_l_etape():
    # Utile à la mise en page : une étape tout en portrait ne se compose pas
    # comme une étape tout en paysage.
    photos = [_photo("a.jpg", 0), _photo("b.jpg", 1000), _photo("c.jpg", 2000, 3000, 4000)]
    contenu = recit.construire_contenu(ETAPE, photos, [])
    entete = contenu[0]["text"]
    assert "2 en paysage" in entete
    assert "1 en portrait" in entete


def test_le_chemin_du_fichier_accompagne_chaque_photo():
    # Ce qui permettra de retrouver l'original au moment de l'impression.
    photo = PhotoMeta(id="a.jpg", chemin="/voyage/Irlande/a.jpg", taken_at=0,
                      lat=38.8, lon=-9.4, width=4000, height=3000)
    assert "/voyage/Irlande/a.jpg" in recit.decrire_une_photo(photo)


# --- Table des matières : decrire() puis proposition() -----------------------


def _pm(identifiant, instant=0, lat=53.34, lon=-6.26):
    return PhotoMeta(id=identifiant, chemin=f"/v/{identifiant}", taken_at=instant,
                     lat=lat, lon=lon, width=4000, height=3000)


PHOTOS_TABLE = [_pm("a.jpg", 0), _pm("b.jpg", 1000), _pm("c.jpg", 2000)]
ETAPES_TABLE = [
    Stage(rank=0, start_at=0, end_at=1000, photo_ids=("a.jpg", "b.jpg"),
          kind=StageKind.SEJOUR, name="Donegal"),
    Stage(rank=1, start_at=2000, end_at=2000, photo_ids=("c.jpg",),
          kind=StageKind.SEJOUR, name="Dublin"),
]


class ClientDecrivant:
    """Décrit chaque photo qu'on lui envoie, sans rien inventer."""

    def __init__(self):
        self.appels = []
        self.responses = self

    def parse(self, **arguments):
        self.appels.append(arguments)
        identifiants = [
            b["text"].split("]]")[0][2:]
            for b in arguments["input"][0]["content"]
            if b["type"] == "input_text" and b["text"].startswith("[[")
        ]
        rendu = recit._LotDecrit(
            photos=[
                recit._PhotoDite(id=i, description=f"description de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                for i in identifiants
            ]
        )
        return type("Reponse", (), {"output_parsed": rendu})()


def test_decrire_rend_une_partie_par_etape(monkeypatch):
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientDecrivant())

    assert [c.nom for c in table.chapitres] == ["Donegal", "Dublin"]
    assert [len(c.elements) for c in table.chapitres] == [2, 1]
    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]


def test_la_table_en_texte_porte_heure_position_et_chemin(monkeypatch):
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientDecrivant())

    texte = table.en_texte()
    assert "## Donegal (2 photos)" in texte
    assert "[[a.jpg]]" in texte
    assert "53.34000, -6.26000" in texte
    assert "/v/a.jpg" in texte
    assert "01/01/1970" in texte
    assert "description de a.jpg" in texte


def test_decrire_verifie_que_chaque_lot_revient_complet(monkeypatch):
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientPresse:
        class responses:
            @staticmethod
            def parse(**_):
                rendu = recit._LotDecrit(
                    photos=[recit._PhotoDite(id="a.jpg", description="une seule", nature="scène", personnes="", apporte="un moment", reserves="")]
                )
                return type("Reponse", (), {"output_parsed": rendu})()

    with pytest.raises(ValueError, match="jamais décrites"):
        recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientPresse())


def table_simple():
    return recit.TableDesMatieres(
        chapitres=[
            recit.Chapitre(
                nom="Donegal",
                elements=[
                    recit.ElementDeTable(photo=p, description=f"vue de {p.id}")
                    for p in PHOTOS_TABLE[:2]
                ],
            ),
            recit.Chapitre(
                nom="Dublin",
                elements=[
                    recit.ElementDeTable(photo=PHOTOS_TABLE[2], description="vue de c")
                ],
            ),
        ]
    )


def client_proposant(critique, chapitres):
    """`chapitres` : des couples (nom, photo qui ouvre la partie)."""

    class Client:
        def __init__(self):
            self.appels = []
            self.responses = self

        def parse(self, **arguments):
            self.appels.append(arguments)
            rendu = recit._TableProposee(
                critique=critique,
                chapitres=[
                    recit._ChapitrePropose(nom=n, premiere_photo=ouverture)
                    for n, ouverture in chapitres
                ],
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    return Client()


def test_proposition_rend_la_table_recomposee_par_le_modele():
    client = client_proposant(
        "Trop de parties pour un album familial.",
        [("Le voyage entier", "a.jpg")],
    )
    nouvelle = recit.proposition(table_simple(), client=client)

    assert [c.nom for c in nouvelle.chapitres] == ["Le voyage entier"]
    assert nouvelle.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert nouvelle.critique == "Trop de parties pour un album familial."


def test_proposition_reporte_les_descriptions_sans_les_reecrire():
    # Le modèle déplace des frontières ; le code reporte le texte déjà
    # obtenu. Le refaire écrire coûterait cher et le ferait dériver.
    client = client_proposant("…", [("Tout", "a.jpg")])
    nouvelle = recit.proposition(table_simple(), client=client)

    descriptions = [e.description for e in nouvelle.chapitres[0].elements]
    assert descriptions == ["vue de a.jpg", "vue de b.jpg", "vue de c"]


def test_proposition_peut_changer_le_nombre_et_le_nom_des_parties():
    client = client_proposant(
        "…", [("Premier jour", "a.jpg"), ("Second jour", "c.jpg")]
    )
    nouvelle = recit.proposition(table_simple(), client=client)
    assert [c.nom for c in nouvelle.chapitres] == ["Premier jour", "Second jour"]
    assert [len(c.elements) for c in nouvelle.chapitres] == [2, 1]


def test_aucune_photo_ne_peut_se_perdre_dans_une_proposition():
    # Une table n'est qu'une suite de frontières sur une liste qui ne bouge
    # pas : la perte est impossible par construction, plus seulement
    # refusée. C'est ce qui a coûté vingt-huit minutes quand le modèle
    # recopiait les 366 identifiants et en oubliait huit.
    client = client_proposant("…", [("Un", "a.jpg"), ("Deux", "c.jpg")])
    nouvelle = recit.proposition(table_simple(), client=client)
    assert sorted(nouvelle.identifiants) == ["a.jpg", "b.jpg", "c.jpg"]


def test_proposition_refuse_deux_parties_au_meme_endroit():
    client = client_proposant("…", [("Un", "a.jpg"), ("Deux", "a.jpg")])
    with pytest.raises(ValueError, match="desordre"):
        recit.proposition(table_simple(), client=client)


def test_proposition_refuse_une_coupure_sur_une_photo_inconnue():
    client = client_proposant("…", [("Tout", "a.jpg"), ("Ailleurs", "z.jpg")])
    with pytest.raises(ValueError, match="photo inconnue"):
        recit.proposition(table_simple(), client=client)


def test_proposition_doit_commencer_a_la_premiere_photo():
    # Sans quoi les photos d'avant la première coupure disparaîtraient.
    client = client_proposant("…", [("Après le début", "b.jpg")])
    with pytest.raises(ValueError, match="premiere photo"):
        recit.proposition(table_simple(), client=client)


def test_proposition_refuse_une_partie_sans_nom():
    client = client_proposant("…", [("  ", "a.jpg")])
    with pytest.raises(ValueError, match="sans nom"):
        recit.proposition(table_simple(), client=client)


def test_proposition_ne_renvoie_aucune_image():
    # Les descriptions remplacent les photos : renvoyer les images serait
    # payer deux fois ce que la passe précédente a déjà obtenu.
    client = client_proposant("…", [("Tout", "a.jpg")])
    recit.proposition(table_simple(), client=client)

    contenu = client.appels[0]["input"][0]["content"]
    assert all(bloc["type"] == "input_text" for bloc in contenu)
    assert client.appels[0]["instructions"] is recit.INSTRUCTIONS_PROPOSITION


def test_un_identifiant_rendu_avec_ses_crochets_est_accepte(monkeypatch):
    # Mesuré : un modèle rend « a.jpg », un autre « [[a.jpg]] », et le même
    # modèle peut varier. Le garde-fou vise l'identifiant inventé, pas le
    # crochet de trop.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientAvecCrochets:
        class responses:
            @staticmethod
            def parse(**arguments):
                identifiants = [
                    b["text"].split("]]")[0][2:]
                    for b in arguments["input"][0]["content"]
                    if b["type"] == "input_text" and b["text"].startswith("[[")
                ]
                rendu = recit._LotDecrit(
                    photos=[
                        recit._PhotoDite(id=f"[[{i}]]", description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                        for i in identifiants
                    ]
                )
                return type("Reponse", (), {"output_parsed": rendu})()

    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientAvecCrochets())
    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert table.chapitres[0].elements[0].description == "vue de a.jpg"


def test_une_proposition_avec_crochets_est_acceptee():
    client = client_proposant("…", [("Tout", "[[a.jpg]]")])
    nouvelle = recit.proposition(table_simple(), client=client)
    assert nouvelle.identifiants == ["a.jpg", "b.jpg", "c.jpg"]


def test_un_identifiant_vraiment_inconnu_reste_refuse():
    # La tolérance aux crochets ne doit pas ouvrir la porte à un
    # identifiant inventé.
    client = client_proposant("…", [("Tout", "a.jpg"), ("Ailleurs", "[[z.jpg]]")])
    with pytest.raises(ValueError, match="photo inconnue"):
        recit.proposition(table_simple(), client=client)


def test_les_deux_passes_utilisent_des_modeles_distincts(monkeypatch):
    # Décrire est perceptif et répétitif — un petit modèle tient, et c'est la
    # passe qui pèse. Recomposer la table est un jugement.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    decrivant = ClientDecrivant()
    recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=decrivant)
    assert decrivant.appels[0]["model"] == recit.MODELE_DESCRIPTION

    proposant = client_proposant("…", [("Tout", "a.jpg")])
    recit.proposition(table_simple(), client=proposant)
    assert proposant.appels[0]["model"] == recit.MODELE_PROPOSITION
    assert recit.MODELE_DESCRIPTION != recit.MODELE_PROPOSITION


def test_la_table_se_relit_comme_un_decoupage():
    # Ce qui permet d'afficher le résultat avec les outils du découpage.
    etapes = table_simple().en_etapes()
    assert [e.name for e in etapes] == ["Donegal", "Dublin"]
    assert [e.photo_ids for e in etapes] == [("a.jpg", "b.jpg"), ("c.jpg",)]
    assert [e.rank for e in etapes] == [0, 1]
    assert etapes[0].start_at == 0 and etapes[0].end_at == 1000


def test_une_partie_vide_ne_donne_pas_d_etape():
    table = recit.TableDesMatieres(
        chapitres=[recit.Chapitre(nom="Vide", elements=[]), *table_simple().chapitres]
    )
    assert [e.name for e in table.en_etapes()] == ["Donegal", "Dublin"]


def test_la_table_se_serialise_et_se_relit_a_l_identique():
    # Composer une table coûte une demi-heure et de l'argent réel : elle doit
    # pouvoir être relue sans être recalculée.
    import json

    depart = recit.proposition(
        table_simple(),
        client=client_proposant("Trop de parties.", [("Tout", "a.jpg")]),
    )
    relue = recit.TableDesMatieres.depuis_dict(json.loads(json.dumps(depart.en_dict())))

    assert relue.critique == depart.critique
    assert relue.identifiants == depart.identifiants
    assert [c.nom for c in relue.chapitres] == [c.nom for c in depart.chapitres]
    element = relue.chapitres[0].elements[0]
    assert element.description == depart.chapitres[0].elements[0].description
    assert element.photo == depart.chapitres[0].elements[0].photo


def test_decrire_signale_son_avancement_apres_chaque_lot(monkeypatch):
    # Une passe qui dure une demi-heure sans rien dire est indistinguable
    # d'une passe bloquée.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "TAILLE_LOT_DESCRIPTION", 2)
    vus = []

    recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE,
        client=ClientDecrivant(),
        avancement=lambda faites, total: vus.append((faites, total)),
    )

    # Trois photos, lots de deux : deux lots pour la première étape, un pour
    # la seconde. Le total reste le même du début à la fin.
    assert vus == [(2, 3), (3, 3)]


def test_un_lot_imparfait_est_redemande(monkeypatch):
    # Mesuré : à la 275e photo sur 366, le modèle a décrit une image d'un
    # autre lot, et l'échec a jeté vingt minutes déjà payées.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    essais = {"n": 0}

    class ClientCapricieux:
        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            essais["n"] += 1
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            # Le premier appel de chaque lot décrit une photo étrangère.
            if essais["n"] % 2 == 1:
                identifiants = [*identifiants[:-1], "intruse.jpg"]
            rendu = recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in identifiants
                ]
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    plaintes = []
    table = recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE,
        client=ClientCapricieux(), journal=plaintes.append,
    )

    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert any("lot repris" in p for p in plaintes)


def test_un_lot_toujours_faux_finit_par_echouer(monkeypatch):
    # Le rejeu n'est pas un blanc-seing : une photo qui n'est jamais décrite
    # doit encore faire échouer la passe.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientObstine:
        class responses:
            @staticmethod
            def parse(**_):
                rendu = recit._LotDecrit(
                    photos=[recit._PhotoDite(id="a.jpg", description="une seule", nature="scène", personnes="", apporte="un moment", reserves="")]
                )
                return type("Reponse", (), {"output_parsed": rendu})()

    with pytest.raises(ValueError, match="après 3 essais"):
        recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientObstine())


def test_une_reponse_illisible_fait_rejouer_le_lot(monkeypatch):
    # Mesuré : au deuxième lot d'un vrai passage, le modèle a fermé sa liste
    # par une contre-oblique de trop. La réponse entière était illisible, et
    # l'erreur remontait jusqu'à tuer une passe de 366 photos.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    essais = {"n": 0}

    class ClientBredouillant:
        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            essais["n"] += 1
            if essais["n"] == 1:
                recit._LotDecrit.model_validate_json('{"photos": [{"id"')
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            rendu = recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in identifiants
                ]
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    plaintes = []
    table = recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE,
        client=ClientBredouillant(), journal=plaintes.append,
    )

    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert any("appel manqué" in p for p in plaintes)


def test_une_reponse_toujours_illisible_finit_par_echouer(monkeypatch):
    # Rejouer n'est pas ignorer : trois réponses cassées font échouer, et
    # l'erreur d'origine remonte telle quelle plutôt que déguisée.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientIncomprehensible:
        class responses:
            @staticmethod
            def parse(**_):
                recit._LotDecrit.model_validate_json("pas du json")

    with pytest.raises(ValidationError):
        recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientIncomprehensible())


def test_un_fournisseur_sorti_en_erreur_fait_rejouer_le_lot(monkeypatch):
    # Mesuré : « claude a échoué (code 1) : » et rien d'autre, à la 167e
    # photo sur 366. Le transport avait lâché ; les photos n'y étaient pour
    # rien, et tout a été jeté.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit.time, "sleep", lambda _: None)
    essais = {"n": 0}

    class ClientQuiTombe:
        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            essais["n"] += 1
            if essais["n"] == 1:
                raise AppelRate("claude a échoué (code 1) : ")
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            rendu = recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in identifiants
                ]
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    plaintes = []
    table = recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE,
        client=ClientQuiTombe(), journal=plaintes.append,
    )

    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert any("appel manqué" in p for p in plaintes)


def test_une_passe_interrompue_ne_redemande_pas_ce_qui_est_su(monkeypatch):
    # Trois passages de suite ont jeté leur travail en tombant à mi-chemin.
    # Ce qui est décrit doit l'être pour de bon.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    faite = recit.TableDesMatieres(chapitres=[
        recit.Chapitre(nom="Étape", elements=[
            recit.ElementDeTable(
                photo=next(p for p in PHOTOS_TABLE if p.id == "a.jpg"),
                description="déjà vue hier", nature="paysage",
                personnes="", apporte="le seul lever de soleil", reserves="",
            )
        ])
    ])
    vus = []

    class ClientCompteur(ClientDecrivant):
        def parse(self, **arguments):
            vus.extend(
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            )
            return super().parse(**arguments)

    table = recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE, client=ClientCompteur(), deja=faite,
    )

    assert "a.jpg" not in vus, "une photo déjà décrite a été redemandée"
    assert sorted(vus) == ["b.jpg", "c.jpg"]
    # Et elle est bien dans le résultat, avec sa description d'origine.
    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    element = table.chapitres[0].elements[0]
    assert element.description == "déjà vue hier"
    assert element.apporte == "le seul lever de soleil"


def test_chaque_lot_est_rendu_des_qu_il_est_obtenu(monkeypatch):
    # Écrire à la fin, c'est ne rien écrire quand ça casse au milieu.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "TAILLE_LOT_DESCRIPTION", 2)
    etats = []

    recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE, client=ClientDecrivant(),
        apres_chaque_lot=lambda table: etats.append(list(table.identifiants)),
    )

    assert etats == [["a.jpg", "b.jpg"], ["a.jpg", "b.jpg", "c.jpg"]]


def test_ce_qui_est_rendu_en_cours_de_route_se_relit(monkeypatch):
    # La table partielle doit avoir la forme définitive, sans quoi la
    # reprise ne pourrait pas la relire.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "TAILLE_LOT_DESCRIPTION", 2)
    etats = []

    recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE, client=ClientDecrivant(),
        apres_chaque_lot=etats.append,
    )

    relue = recit.TableDesMatieres.depuis_dict(
        json.loads(json.dumps(etats[0].en_dict()))
    )
    assert relue.identifiants == ["a.jpg", "b.jpg"]


# --- Troisième passe : choisir ce qui sera imprimé ---------------------------


def client_choisissant(raison, chapitres):
    class Client:
        def __init__(self):
            self.appels = []
            self.responses = self

        def parse(self, **arguments):
            self.appels.append(arguments)
            rendu = recit._ChoixPropose(
                raison=raison,
                chapitres=[
                    recit._ChapitreChoisi(nom=n, photos=list(ids))
                    for n, ids in chapitres
                ],
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    return Client()


def test_choisir_ne_garde_que_les_photos_retenues():
    client = client_choisissant(
        "Donegal compte plus que Dublin ici.",
        [("Donegal", ["b.jpg"]), ("Dublin", ["c.jpg"])],
    )
    album = recit.choisir(table_simple(), client=client)

    assert [c.nom for c in album.chapitres] == ["Donegal", "Dublin"]
    assert album.identifiants == ["b.jpg", "c.jpg"]
    assert album.critique == "Donegal compte plus que Dublin ici."


def test_choisir_conserve_les_descriptions_deja_obtenues():
    client = client_choisissant("…", [("Donegal", ["a.jpg"]), ("Dublin", [])])
    album = recit.choisir(table_simple(), client=client)
    assert album.chapitres[0].elements[0].description == "vue de a.jpg"


def test_une_partie_peut_ne_rien_garder():
    # Un chapitre qui n'a rien donné de bon n'imprime rien, et le dire est
    # une réponse valable.
    client = client_choisissant("…", [("Donegal", ["a.jpg"]), ("Dublin", [])])
    album = recit.choisir(table_simple(), client=client)

    assert album.chapitres[1].elements == []
    # La partie vide reste dans la table — savoir qu'un moment n'a rien donné
    # est une information — mais ne devient pas une étape à imprimer.
    assert len(album.chapitres) == 2
    assert [e.name for e in album.en_etapes()] == ["Donegal"]


def test_choisir_refuse_plus_de_cinq_photos():
    beaucoup = recit.TableDesMatieres(
        chapitres=[
            recit.Chapitre(
                nom="Dublin",
                elements=[
                    recit.ElementDeTable(photo=_pm(f"p{i}.jpg", i), description="…")
                    for i in range(8)
                ],
            )
        ]
    )
    client = client_choisissant("…", [("Dublin", [f"p{i}.jpg" for i in range(6)])])

    with pytest.raises(ValueError, match="5 au plus"):
        recit.choisir(beaucoup, client=client)


def test_choisir_refuse_une_photo_venue_d_une_autre_partie():
    # La piocher ailleurs déplacerait une image sans que personne l'ait décidé.
    client = client_choisissant("…", [("Donegal", ["c.jpg"]), ("Dublin", [])])
    with pytest.raises(ValueError, match="venues d'ailleurs"):
        recit.choisir(table_simple(), client=client)


def test_choisir_refuse_une_photo_retenue_deux_fois():
    client = client_choisissant("…", [("Donegal", ["a.jpg", "a.jpg"]), ("Dublin", [])])
    with pytest.raises(ValueError, match="deux fois"):
        recit.choisir(table_simple(), client=client)


def test_choisir_refuse_de_restructurer_la_table():
    # Cette passe vient après la recomposition, qui a déjà tranché la
    # question : elle choisit, elle ne redécoupe pas.
    client = client_choisissant("…", [("Tout ensemble", ["a.jpg"])])
    with pytest.raises(ValueError, match="1 parties choisies pour 2"):
        recit.choisir(table_simple(), client=client)


def test_choisir_ne_renvoie_aucune_image():
    # Les descriptions suffisent : la passe précédente a déjà regardé.
    client = client_choisissant("…", [("Donegal", ["a.jpg"]), ("Dublin", ["c.jpg"])])
    recit.choisir(table_simple(), client=client)

    contenu = client.appels[0]["input"][0]["content"]
    assert all(bloc["type"] == "input_text" for bloc in contenu)
    assert client.appels[0]["instructions"] is recit.INSTRUCTIONS_CHOIX


# --- Note esthétique ---------------------------------------------------------







def test_un_client_qui_lit_les_fichiers_recoit_les_originaux(monkeypatch):
    # C'est ce qui rend la note fiable : à 512 px, un flou de bougé ne se
    # voit plus et un cadrage limite se juge mal.
    encodages = []
    monkeypatch.setattr(
        recit, "encoder_image",
        lambda chemin, *a, **k: encodages.append(chemin) or "AAAA",
    )

    class ClientLecteur(ClientDecrivant):
        lit_les_fichiers = True

    client = ClientLecteur()
    recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=client)

    # Aucune image n'a été réduite ni encodée.
    assert encodages == []
    contenu = client.appels[0]["input"][0]["content"]
    chemins = [b["chemin"] for b in contenu if b["type"] == "input_chemin"]
    assert chemins == ["/v/a.jpg", "/v/b.jpg"]
    assert not any(b["type"] == "input_image" for b in contenu)


def test_un_client_ordinaire_recoit_toujours_des_images_reduites(monkeypatch):
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    client = ClientDecrivant()
    recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=client)

    contenu = client.appels[0]["input"][0]["content"]
    assert any(b["type"] == "input_image" for b in contenu)
    assert not any(b["type"] == "input_chemin" for b in contenu)



def test_une_reprise_ne_redemande_que_les_photos_manquantes(monkeypatch):
    # Redemander le lot entier rejouait le même dé : mesuré sur un vrai
    # passage, six photos manquaient, puis quatre, puis quatre encore.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    demandes = []

    class ClientOublieux:
        def __init__(self):
            self.appels = 0
            self.responses = self

        def parse(self, **arguments):
            self.appels += 1
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            demandes.append(list(identifiants))
            # Au premier tour, il en oublie une ; ensuite il répond bien.
            rendus = identifiants[:-1] if self.appels == 1 else identifiants
            return type("Reponse", (), {"output_parsed": recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in rendus
                ]
            )})()

    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientOublieux())

    # Premier appel : les deux photos de l'étape. Reprise : la seule qui manque.
    assert demandes[0] == ["a.jpg", "b.jpg"]
    assert demandes[1] == ["b.jpg"]
    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]


def test_une_photo_etrangere_n_annule_pas_le_travail_des_autres(monkeypatch):
    # Le modèle décrit parfois une voisine : ce n'est pas une raison de jeter
    # les descriptions correctes du même appel.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientBavard:
        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            rendus = [*identifiants, "intruse.jpg"]
            return type("Reponse", (), {"output_parsed": recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description=f"vue de {i}", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in rendus
                ]
            )})()

    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientBavard())

    # Les photos du lot sont bien décrites…
    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    # …et l'intruse n'a pas trouvé sa place dans la table. Elle ne
    # correspond à aucune photo réelle : la laisser entrer, c'est inventer
    # une image dans un album.
    assert "intruse.jpg" not in table.identifiants
    assert all(
        e.photo.id in {"a.jpg", "b.jpg", "c.jpg"}
        for c in table.chapitres for e in c.elements
    )


def test_les_originaux_partent_par_lots_plus_petits(monkeypatch):
    # Un original de 4 000 pixels occupe le contexte sans commune mesure avec
    # une vignette : vingt-cinq d'un coup et le modèle s'arrête en chemin.
    assert recit.TAILLE_LOT_ORIGINAUX < recit.TAILLE_LOT_DESCRIPTION

    grande = dataclasses.replace(
        ETAPES_TABLE[0], photo_ids=tuple(f"p{i}.jpg" for i in range(20))
    )
    photos = [_pm(f"p{i}.jpg", i * 1000) for i in range(20)]
    tailles = []

    class ClientLecteur:
        lit_les_fichiers = True

        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            tailles.append(len(identifiants))
            return type("Reponse", (), {"output_parsed": recit._LotDecrit(
                photos=[
                    recit._PhotoDite(id=i, description="…", nature="scène", personnes="", apporte="un moment", reserves="")
                    for i in identifiants
                ]
            )})()

    recit.decrire([grande], photos, client=ClientLecteur())
    assert max(tailles) <= recit.TAILLE_LOT_ORIGINAUX


# --- Coupure réseau ----------------------------------------------------------


class PanneDeReseau(Exception):
    """Imite APIConnectionError : reconnue par son nom, sans importer le SDK."""

    pass


class APIConnectionError(Exception):
    pass


def test_une_coupure_reseau_est_rejouee(monkeypatch):
    # Mesuré : une coupure d'une seconde a interrompu une passe à la 275e
    # photo sur 366, jetant six minutes de descriptions déjà obtenues.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "ATTENTE_RESEAU_S", 0.0)
    tentatives = {"n": 0}

    class ClientCoupe(ClientDecrivant):
        def parse(self, **arguments):
            tentatives["n"] += 1
            if tentatives["n"] == 1:
                raise APIConnectionError("Connection error.")
            return super().parse(**arguments)

    plaintes = []
    table = recit.decrire(
        ETAPES_TABLE, PHOTOS_TABLE, client=ClientCoupe(), journal=plaintes.append
    )

    assert table.identifiants == ["a.jpg", "b.jpg", "c.jpg"]
    assert any("réseau interrompu" in p for p in plaintes)


def test_une_coupure_qui_dure_finit_par_echouer(monkeypatch):
    # Le rejeu n'est pas infini : une panne durable doit remonter.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "ATTENTE_RESEAU_S", 0.0)

    class ClientMort:
        class responses:
            @staticmethod
            def parse(**_):
                raise APIConnectionError("Connection error.")

    with pytest.raises(APIConnectionError):
        recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientMort())


def test_une_erreur_qui_n_est_pas_reseau_remonte_aussitot(monkeypatch):
    # Rejouer une erreur de contrat serait perdre du temps : elle n'apprend
    # rien de plus au second essai.
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")
    monkeypatch.setattr(recit, "ATTENTE_RESEAU_S", 0.0)
    tentatives = {"n": 0}

    class ClientFautif:
        class responses:
            @staticmethod
            def parse(**_):
                tentatives["n"] += 1
                raise ValueError("clé d'API invalide")

    with pytest.raises(ValueError, match="clé d'API"):
        recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientFautif())
    assert tentatives["n"] == 1


# --- Ce qui sert à décider, recueilli pendant la description -----------------


def test_les_quatre_champs_traversent_la_description(monkeypatch):
    monkeypatch.setattr(recit, "encoder_image", lambda *a, **k: "AAAA")

    class ClientRenseignant:
        def __init__(self):
            self.responses = self

        def parse(self, **arguments):
            identifiants = [
                b["text"].split("]]")[0][2:]
                for b in arguments["input"][0]["content"]
                if b["type"] == "input_text" and b["text"].startswith("[[")
            ]
            rendu = recit._LotDecrit(
                photos=[
                    recit._PhotoDite(
                        id=i, description=f"vue de {i}",
                        nature="document", personnes="deux enfants qui sourient",
                        apporte="le seul moment sur la plage",
                        reserves="très ressemblante à la précédente",
                    )
                    for i in identifiants
                ]
            )
            return type("Reponse", (), {"output_parsed": rendu})()

    table = recit.decrire(ETAPES_TABLE, PHOTOS_TABLE, client=ClientRenseignant())
    element = table.chapitres[0].elements[0]
    assert element.nature == "document"
    assert element.personnes == "deux enfants qui sourient"
    assert element.apporte == "le seul moment sur la plage"
    assert element.reserves == "très ressemblante à la précédente"


def test_les_quatre_champs_sont_lisibles_dans_le_texte_de_la_table():
    # C'est par ce texte que la passe de choix les reçoit : ce qui n'y est
    # pas n'existe pas pour la suite.
    table = recit.TableDesMatieres(
        chapitres=[
            recit.Chapitre(
                nom="Dublin",
                elements=[
                    recit.ElementDeTable(
                        photo=_pm("a.jpg"), description="Une cour.",
                        nature="monument", personnes="trois personnes de dos",
                        apporte="la seule vue de la cour sous verrière",
                        reserves="",
                    )
                ],
            )
        ]
    )
    texte = table.en_texte()
    assert "nature : monument" in texte
    assert "personnes : trois personnes de dos" in texte
    assert "apporte : la seule vue de la cour sous verrière" in texte
    # Un champ vide ne pollue pas le texte.
    assert "réserves" not in texte


def test_les_quatre_champs_survivent_a_l_enregistrement():
    import json

    depart = recit.TableDesMatieres(
        chapitres=[
            recit.Chapitre(
                nom="Dublin",
                elements=[
                    recit.ElementDeTable(
                        photo=_pm("a.jpg"), description="Une cour.",
                        nature="monument", personnes="deux", apporte="unique",
                        reserves="floue",
                    )
                ],
            )
        ]
    )
    relue = recit.TableDesMatieres.depuis_dict(json.loads(json.dumps(depart.en_dict())))
    element = relue.chapitres[0].elements[0]
    assert element.nature == "monument"
    assert element.personnes == "deux"
    assert element.apporte == "unique"
    assert element.reserves == "floue"


def test_une_table_ancienne_sans_ces_champs_se_relit_quand_meme():
    # Les tables enregistrées avant ce changement doivent rester lisibles.
    ancienne = {
        "critique": "",
        "chapitres": [
            {
                "nom": "Dublin",
                "elements": [
                    {
                        "description": "Une cour.",
                        "photo": {
                            "id": "a.jpg", "chemin": "/v/a.jpg", "taken_at": 0,
                            "lat": 53.3, "lon": -6.2, "width": 4000, "height": 3000,
                        },
                    }
                ],
            }
        ],
    }
    element = recit.TableDesMatieres.depuis_dict(ancienne).chapitres[0].elements[0]
    assert element.nature == "" and element.apporte == ""


def test_la_consigne_demande_bien_ces_quatre_informations():
    for attendu in ("nature", "personnes", "apporte", "réserves"):
        assert attendu in recit.INSTRUCTIONS_DESCRIPTION
    # Et la passe de choix sait quoi en faire.
    for attendu in ("nature", "apporte", "réserves"):
        assert attendu in recit.INSTRUCTIONS_CHOIX
