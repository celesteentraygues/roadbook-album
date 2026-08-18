import base64
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from album import client_claude


class Attendu(BaseModel):
    id: str
    description: str


def _contenu(nb_images: int = 1) -> list[dict]:
    image = base64.standard_b64encode(b"pas vraiment une image").decode()
    blocs: list[dict] = [{"type": "input_text", "text": "[[a.jpg]] 01/01/2026 12h00"}]
    for _ in range(nb_images):
        blocs.append({
            "type": "input_image",
            "image_url": f"data:image/jpeg;base64,{image}",
        })
    return blocs


def _faux_appel(monkeypatch, resultat: str, code: int = 0, erreur: bool = False):
    """Remplace l'appel réel, et note les arguments passés à la commande."""
    vus: dict = {}

    class Termine:
        returncode = code
        stdout = json.dumps({
            "is_error": erreur,
            "result": resultat,
            "duration_ms": 1234,
            "total_cost_usd": 0.073,
            "num_turns": 26,
        })
        stderr = "quelque chose a mal tourné"

    def faux_run(arguments, **options):
        vus["arguments"] = arguments
        vus["invite"] = arguments[-1]
        return Termine()

    monkeypatch.setattr(client_claude.subprocess, "run", faux_run)
    return vus


def test_la_reponse_est_validee_contre_le_modele_attendu(monkeypatch):
    _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "Une chambre."}')
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )

    assert reponse.output_parsed.id == "a.jpg"
    assert reponse.output_parsed.description == "Une chambre."


def test_un_bloc_markdown_autour_du_json_est_accepte(monkeypatch):
    # La consigne « sans bloc markdown » ne suffit pas toujours, et refuser
    # la réponse pour trois accents graves serait pointilleux.
    _faux_appel(monkeypatch, '```json\n{"id": "a.jpg", "description": "Une chambre."}\n```')
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.id == "a.jpg"


def test_les_images_deviennent_des_fichiers_a_lire(monkeypatch):
    # C'est tout l'intérêt : le modèle lit les fichiers avec son propre
    # outillage au lieu de recevoir des images encodées.
    vus = _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode()

    client.responses.parse(
        instructions="Décris.",
        input=[{"role": "user", "content": _contenu(nb_images=3)}],
        text_format=Attendu,
    )

    assert vus["invite"].count("image à lire") == 3
    # Trois images distinctes, pas trois fois la même.
    assert vus["invite"].count("image-000.jpg") == 1
    assert vus["invite"].count("image-002.jpg") == 1


def test_le_schema_attendu_est_annonce_au_modele(monkeypatch):
    vus = _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode()

    client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )

    assert "description" in vus["invite"]
    assert "properties" in vus["invite"]


def test_les_instructions_partent_en_prompt_systeme(monkeypatch):
    vus = _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode(modele="claude-haiku-4-5")

    client.responses.parse(
        instructions="Tu décris des photos.",
        input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )

    arguments = vus["arguments"]
    assert "--system-prompt" in arguments
    assert arguments[arguments.index("--system-prompt") + 1] == "Tu décris des photos."
    assert arguments[arguments.index("--model") + 1] == "claude-haiku-4-5"
    assert "--print" in arguments


def test_les_reglages_de_l_api_directe_sont_ignores_sans_broncher(monkeypatch):
    # recit.py passe model= et max_output_tokens= à tous ses clients : ils
    # désignent des réglages qui n'ont pas cours ici.
    _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        model="gpt-5.4-mini", max_output_tokens=16000,
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.id == "a.jpg"


def test_un_code_de_retour_non_nul_leve_une_erreur(monkeypatch):
    _faux_appel(monkeypatch, "", code=1)
    client = client_claude.ClientClaudeCode()

    with pytest.raises(RuntimeError, match="code 1"):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )


def test_une_erreur_annoncee_par_claude_leve_une_erreur(monkeypatch):
    _faux_appel(monkeypatch, "quota dépassé", erreur=True)
    client = client_claude.ClientClaudeCode()

    with pytest.raises(RuntimeError, match="quota dépassé"):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )


def test_une_reponse_hors_schema_est_refusee(monkeypatch):
    # Le garde-fou de recit.py ne suffit pas : encore faut-il que la réponse
    # ait la forme attendue avant d'arriver jusqu'à lui.
    _faux_appel(monkeypatch, '{"id": "a.jpg"}')
    client = client_claude.ClientClaudeCode()

    with pytest.raises(Exception):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )


def test_le_journal_rapporte_cout_et_duree(monkeypatch):
    _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    dits: list[str] = []
    client = client_claude.ClientClaudeCode(journal=dits.append)

    client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )

    assert len(dits) == 1
    assert "0.073" in dits[0] and "26 tours" in dits[0]


def test_les_fichiers_temporaires_ne_survivent_pas_a_l_appel(monkeypatch):
    vus = _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode()

    client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )

    chemin = vus["invite"].split("image à lire : ")[1].split(")")[0]
    assert not Path(chemin).exists()


def test_un_chemin_est_transmis_tel_quel_sans_recopie(monkeypatch):
    # L'original, en pleine résolution : tout l'intérêt de cette voie.
    vus = _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "…"}')
    client = client_claude.ClientClaudeCode()

    client.responses.parse(
        instructions="Décris.",
        input=[{"role": "user", "content": [
            {"type": "input_text", "text": "[[a.jpg]] 01/01/2026"},
            {"type": "input_chemin", "chemin": "/photos/Irlande/a.jpg"},
        ]}],
        text_format=Attendu,
    )

    assert "/photos/Irlande/a.jpg" in vus["invite"]
    assert "image-000.jpg" not in vus["invite"]


def test_par_defaut_le_client_recoit_des_images_reduites():
    # Vingt-cinq photos réduites tiennent dans un appel ; vingt-cinq
    # originaux de 4 000 pixels saturent le contexte.
    assert client_claude.ClientClaudeCode().lit_les_fichiers is False


def test_les_originaux_se_demandent_explicitement():
    # Le choix reste offert, il n'est simplement plus le défaut.
    assert client_claude.ClientClaudeCode(originaux=True).lit_les_fichiers is True


def test_une_phrase_avant_le_json_ne_fait_pas_echouer(monkeypatch):
    # Mesuré : « Deux des 8 fichiers (les…) » précédait le bloc markdown.
    # Exiger un JSON nu revenait à jeter un lot entier pour une politesse.
    _faux_appel(
        monkeypatch,
        'Deux des fichiers étaient illisibles, voici les autres :\n\n'
        '```json\n{"id": "a.jpg", "description": "Une chambre."}\n```',
    )
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.id == "a.jpg"


def test_un_json_nu_precede_de_texte_est_retrouve(monkeypatch):
    # Sans bloc markdown non plus : on prend de la première accolade à la
    # dernière.
    _faux_appel(
        monkeypatch,
        'Voici le résultat.\n{"id": "a.jpg", "description": "Une chambre."}\nVoilà.',
    )
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.description == "Une chambre."


def test_un_texte_sans_aucun_json_echoue_clairement(monkeypatch):
    # L'élargissement ne doit pas transformer n'importe quoi en réponse.
    _faux_appel(monkeypatch, "Je n'ai pas pu lire ces images.")
    client = client_claude.ClientClaudeCode()

    with pytest.raises(Exception):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )


def test_juger_et_decrire_ne_demandent_pas_le_meme_modele():
    # Décrire trois cent soixante photos est du constat répété, où le plus
    # petit modèle suffit ; critiquer la table et choisir ce qu'on imprime
    # est un avis rendu deux fois, sans aucune image.
    assert client_claude.MODELE_JUGEMENT != client_claude.MODELE_DEFAUT
    assert "haiku" in client_claude.MODELE_DEFAUT


def test_une_contre_oblique_interdite_par_json_est_retiree(monkeypatch):
    # Mesuré au deuxième lot d'un vrai passage : le modèle a fermé sa liste
    # par « \] ». JSON n'autorise pas cet échappement, et vingt-cinq photos
    # déjà décrites devenaient illisibles.
    _faux_appel(monkeypatch, '{"id": "a.jpg", "description": "Une chambre."\\}')
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.description == "Une chambre."


def test_les_echappements_legitimes_sont_conserves(monkeypatch):
    # Le nettoyage ne doit pas abîmer ce qui est valide : un retour à la
    # ligne, un guillemet échappé, une contre-oblique littérale.
    _faux_appel(
        monkeypatch,
        '{"id": "a.jpg", "description": "Elle a dit \\"oui\\",\\nnet."}',
    )
    client = client_claude.ClientClaudeCode()

    reponse = client.responses.parse(
        instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
        text_format=Attendu,
    )
    assert reponse.output_parsed.description == 'Elle a dit "oui",\nnet.'


def test_une_contre_oblique_litterale_survit_au_nettoyage():
    # « \\] » est une contre-oblique suivie d'un crochet, parfaitement
    # valide : c'est le cas qu'une expression régulière naïve casserait.
    propre = client_claude._sans_echappements_invalides('{"a": "c:\\\\"}')
    assert propre == '{"a": "c:\\\\"}'


def test_un_echec_muet_sur_stderr_est_lu_sur_la_sortie_standard(monkeypatch):
    # Mesuré : « claude a échoué (code 1) : » et rien après. Le message
    # était sur la sortie standard, en JSON, et on levait avant de la lire —
    # l'échec restait indiagnosticable.
    _faux_appel(monkeypatch, "", code=1)

    class Muet:
        returncode = 1
        stdout = '{"is_error": true, "result": "limite d\'usage atteinte"}'
        stderr = "   "

    monkeypatch.setattr(client_claude.subprocess, "run", lambda *a, **k: Muet())
    client = client_claude.ClientClaudeCode()

    with pytest.raises(client_claude.AppelRate, match="limite d'usage atteinte"):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )


def test_un_echec_de_claude_se_rejoue_plutot_qu_il_ne_tue_la_passe(monkeypatch):
    # Le type de l'erreur est ce qui permet à recit de la rejouer sans rien
    # savoir du fournisseur.
    _faux_appel(monkeypatch, "", code=1)
    client = client_claude.ClientClaudeCode()

    with pytest.raises(client_claude.AppelRate):
        client.responses.parse(
            instructions="Décris.", input=[{"role": "user", "content": _contenu()}],
            text_format=Attendu,
        )
