"""Client de rechange : Claude Code en ligne de commande, au lieu d'une API.

`recit.py` ne connaît de son fournisseur qu'un objet avec `.responses.parse()`.
Ce module en fournit un second, adossé à `claude -p`, qu'on injecte au même
endroit que les clients factices des tests. Aucune ligne de `recit.py` ne
change.

Ce que ça donne en plus : le modèle **lit les fichiers** au lieu de recevoir
des images encodées, il dispose de tout l'outillage de Claude Code, et son
contexte est large. Ce que ça coûte : chaque appel réamorce l'agent complet —
mesuré à 20 000 jetons de contexte système, soit 0,047 $ pour une seule photo.
Le lot est donc obligatoire : 25 photos en un appel reviennent à 0,073 $, un
vingtième du prix par photo.

Destiné au développement. Pour un vrai volume, l'API directe reste moins
chère et deux fois plus rapide.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from album.erreurs import AppelRate

COMMANDE = "claude"
MODELE_DEFAUT = "claude-haiku-4-5"
"""Pour décrire : le plus petit modèle suffit à dire ce qu'on voit."""

MODELE_JUGEMENT = "claude-opus-5"
"""Pour critiquer et choisir : deux appels sans image, où tout se joue.

Décrire trois cent soixante photos et juger une table des matières ne
demandent pas la même chose. Le premier travail est du constat, répété ;
le second est un avis, rendu une fois. Ce n'est pas la même dépense non
plus : deux appels au modèle le plus capable coûtent moins que quinze lots
de description."""

DELAI_MAX_S = 900
"""Au-delà, l'appel est abandonné. Un lot de 25 photos prend une minute :
ce plafond laisse une marge large sans laisser un appel bloqué pour toujours."""

_BLOC_JSON = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)

_ECHAPPEMENTS_VALIDES = set('"\\/bfnrtu')
"""Les seuls caractères que JSON autorise après une contre-oblique."""


def _sans_echappements_invalides(texte: str) -> str:
    """Retire les contre-obliques que JSON refuse.

    Mesuré au deuxième lot d'un vrai passage : le modèle a fermé sa liste
    par `\\]` au lieu de `]`. La contre-oblique n'échappe rien — en JSON
    elle est simplement interdite là — et la réponse entière devenait
    illisible pour vingt-cinq photos déjà décrites.

    On lit de gauche à droite plutôt qu'avec une expression régulière :
    `\\\\]` est une contre-oblique littérale suivie d'un crochet, parfaitement
    valide, et seul un balayage qui consomme les paires sait les distinguer.
    """
    morceaux: list[str] = []
    i = 0
    while i < len(texte):
        caractere = texte[i]
        if caractere != "\\":
            morceaux.append(caractere)
            i += 1
        elif i + 1 < len(texte) and texte[i + 1] in _ECHAPPEMENTS_VALIDES:
            morceaux.append(texte[i : i + 2])
            i += 2
        else:
            # La contre-oblique seule est jetée, le caractère est gardé.
            i += 1
    return "".join(morceaux)


def _sans_balises(texte: str) -> str:
    """Extrait le JSON du texte que rend le modèle.

    La consigne « réponds par du JSON et rien d'autre » ne suffit pas.
    Mesuré, deux fois : il entoure sa réponse d'un bloc markdown, et il la
    fait précéder d'une phrase — « Deux des 8 fichiers… ». Exiger un JSON nu
    revenait à jeter un lot entier pour une politesse.

    On cherche donc d'abord un bloc markdown n'importe où dans le texte, puis,
    à défaut, la première accolade ouvrante et la dernière fermante.
    """
    trouve = _BLOC_JSON.search(texte)
    if trouve:
        return trouve.group(1)

    debut = texte.find("{")
    fin = texte.rfind("}")
    if debut != -1 and fin > debut:
        return texte[debut : fin + 1]
    return texte.strip()


class _Reponse:
    """Ce que `recit.py` attend en retour : un objet portant `output_parsed`."""

    def __init__(self, output_parsed: Any) -> None:
        self.output_parsed = output_parsed


class ClientClaudeCode:
    """Parle à Claude Code comme les autres clients parlent à leur API.

    L'interface imitée est celle d'OpenAI — `client.responses.parse(...)` —
    parce que c'est celle que `recit.py` appelle. Le reste est de la
    traduction : les blocs `input_text` deviennent du texte, les blocs
    `input_image` deviennent des fichiers sur disque que le modèle ira lire.
    """

    def __init__(
        self,
        modele: str = MODELE_DEFAUT,
        commande: str = COMMANDE,
        journal: Any | None = None,
        originaux: bool = False,
    ) -> None:
        self.modele = modele
        self.commande = commande
        self.journal = journal
        self.lit_les_fichiers = originaux
        self.responses = self

    lit_les_fichiers = False
    """Faut-il envoyer les originaux plutôt que des images réduites ?

    Non par défaut, et c'est une mesure qui l'impose. Vingt-cinq photos
    réduites tiennent dans un appel — 57 secondes, descriptions riches, le
    modèle lisant jusqu'au texte d'un plan encadré. Vingt-cinq originaux de
    4 000 pixels saturent le contexte : il en décrit une partie puis
    s'arrête, et rétrécir les lots pour y remédier multiplie les
    réamorçages jusqu'à porter la passe à une heure.

    Le compromis passe par la taille des images, pas par celle des lots :
    `recit.COTE_MAX_DEFAUT` vaut 1024 px, assez pour juger la netteté et le
    cadrage. Le modèle lit toujours des fichiers sur disque — c'est
    l'outillage qu'on venait chercher —, simplement pas les originaux."""

    def parse(
        self,
        *,
        instructions: str,
        input: list[dict[str, Any]],
        text_format: Any,
        model: str | None = None,
        max_output_tokens: int | None = None,
        **_ignores: Any,
    ) -> _Reponse:
        """Un appel, et la réponse validée contre le modèle Pydantic attendu.

        `model` et `max_output_tokens` sont acceptés puis ignorés : ils
        désignent des réglages de l'API directe. Le modèle se choisit à la
        construction du client, et Claude Code gère sa propre sortie.
        """
        contenu = input[0]["content"]
        with tempfile.TemporaryDirectory(prefix="album-lot-") as dossier:
            invite = self._composer(contenu, Path(dossier), text_format)
            brut = self._appeler(instructions, invite)

        propre = _sans_echappements_invalides(_sans_balises(brut))
        return _Reponse(text_format.model_validate_json(propre))

    def _composer(
        self, contenu: list[dict[str, Any]], dossier: Path, text_format: Any
    ) -> str:
        """Le texte de l'invite, images écrites sur disque au passage.

        Le modèle reçoit des chemins plutôt que des images : c'est ce qui lui
        permet de les lire avec son propre outillage, et ce qui rend la suite
        possible — retrouver l'original, en ouvrir une autre, comparer.
        """
        morceaux: list[str] = []
        rang = 0
        for bloc in contenu:
            if bloc["type"] == "input_text":
                morceaux.append(bloc["text"])
            elif bloc["type"] == "input_chemin":
                # L'original, en pleine résolution : c'est tout l'intérêt de
                # cette voie — juger la netteté et le cadrage sur pièces.
                morceaux.append(f"(image à lire : {bloc['chemin']})")
            elif bloc["type"] == "input_image":
                donnees = bloc["image_url"].split("base64,", 1)[-1]
                # Le nom du fichier temporaire ne reprend pas l'identifiant :
                # celui-ci vient d'être annoncé entre doubles crochets juste
                # au-dessus, et c'est lui que le modèle doit rendre. Un chemin
                # qui le répète l'inviterait à recopier le nom du fichier.
                fichier = dossier / f"image-{rang:03d}.jpg"
                fichier.write_bytes(base64.b64decode(donnees))
                morceaux.append(f"(image à lire : {fichier})")
                rang += 1

        schema = json.dumps(text_format.model_json_schema(), ensure_ascii=False)
        morceaux.append(
            "\nLis chacune des images citées ci-dessus, puis réponds par un JSON "
            "valide et rien d'autre — pas de texte autour, pas de bloc markdown. "
            f"Le JSON doit respecter ce schéma :\n{schema}"
        )
        return "\n\n".join(morceaux)

    def _appeler(self, instructions: str, invite: str) -> str:
        arguments = [
            self.commande,
            "--print",
            "--output-format", "json",
            "--allowedTools", "Read",
            "--model", self.modele,
            "--system-prompt", instructions,
            invite,
        ]
        resultat = subprocess.run(
            arguments, capture_output=True, text=True, timeout=DELAI_MAX_S
        )
        if resultat.returncode != 0:
            # Mesuré : sorti en code 1 avec une sortie d'erreur vide. Le
            # message était sur la sortie standard, en JSON, et on levait
            # avant de la lire — « claude a échoué (code 1) : » et rien.
            raise AppelRate(
                f"claude a échoué (code {resultat.returncode}) : "
                f"{(resultat.stderr.strip() or resultat.stdout.strip())[:500]}"
            )

        enveloppe = json.loads(resultat.stdout)
        if enveloppe.get("is_error"):
            raise AppelRate(f"claude a rendu une erreur : {enveloppe.get('result')}")

        if self.journal is not None:
            self.journal(
                f"claude -p : {enveloppe.get('duration_ms', 0) / 1000:.0f} s, "
                f"{enveloppe.get('total_cost_usd', 0):.3f} $, "
                f"{enveloppe.get('num_turns', 0)} tours"
            )
        return enveloppe["result"]
