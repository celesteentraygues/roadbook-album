"""D'un découpage en étapes à la table des matières d'un album.

Trois passes.

`decrire` prend les étapes et leurs photos, et rend une **table des
matières** : une partie par étape, et sous chacune ses photos transformées en
texte — description précise, plus l'heure, la position et le chemin.

`proposition` soumet cette table à un second regard : ce qui ne va pas pour un
album familial imprimé, et la table qu'il composerait à la place. Il peut tout
changer — nombre de parties, noms, découpage, ordre — à une seule condition,
que le code vérifie : aucune photo ne disparaît.

`choisir` ne garde que ce qui sera imprimé : de zéro à cinq photos par
partie, selon l'importance de la partie dans le voyage. Zéro est une réponse
acceptée.

Adaptateur : le seul module qui appelle le réseau, et le seul dont les sorties
ne sont pas déterministes. Les tests vérifient ce qu'on envoie et ce que le
code refuse, jamais ce qui revient.

Les faits ne passent jamais par le modèle. L'heure, la position et le chemin
sont lus dans le fichier : ils accompagnent l'image à l'aller et sont joints
au texte au retour, mais le modèle n'a pas à les recopier. Il ne fournit que
ce que lui seul peut dire — ce que montre l'image.

Écrit pour l'API Responses d'OpenAI : `client.responses.parse`, blocs
`input_text` et `input_image`, sortie lue dans `output_parsed`.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import json
import time
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from album.erreurs import AppelRate
from album.types import PhotoMeta, Stage, StageKind

MODELE_DESCRIPTION = "gpt-5.4-mini"
"""Le modèle qui décrit les photos, une par une.

Décrire ce qu'on voit est perceptif et répétitif : c'est la tâche où un petit
modèle tient, et c'est aussi la passe qui pèse — quelques centaines d'appels
avec image contre un seul pour la suite. Le prendre en gamme au-dessus
coûterait cher pour un gain que rien ne montre."""

MODELE_PROPOSITION = "gpt-5.2"
"""Le modèle qui critique la table et la recompose.

Un seul appel, sans image, mais c'est là qu'est le jugement : décider ce qui
fait un chapitre d'album familial et ce qui n'en fait pas. Ne pas descendre en
gamme ici sans instruction explicite."""

COTE_MAX_DEFAUT = 1024
"""Côté le plus long, en pixels, des images envoyées au modèle.

512 suffisait pour décrire une scène, pas pour la juger : à cette taille un
flou de bougé ne se voit plus et un cadrage limite se juge mal. Or le champ
`reserves` — ce qui plaiderait contre l'impression d'une photo — repose
précisément sur la netteté et le cadrage : il serait aveugle sur ses deux
critères principaux.

Le coût en jetons visuels vaut ⌈largeur/28⌉ × ⌈hauteur/28⌉, soit environ trois
fois celui de 512 px — dérisoire sur un petit modèle, et sans commune mesure
avec des réserves qui ne voudraient rien dire.

Reste sous la limite de 2 000 px que l'API impose à chaque image dès qu'une
requête en porte plus de vingt. Un client qui lit les fichiers ignore cette
valeur : il reçoit les originaux."""

QUALITE_JPEG = 80
"""Qualité de compression des images envoyées. Le sujet reste net après
réduction à `COTE_MAX_DEFAUT`, ce qui est le seul jugement qui compte ici."""

MAX_JETONS_SORTIE = 16000

ESSAIS_RESEAU = 4
"""Combien de fois un appel est rejoué quand le transport échoue.

Mesuré : une coupure réseau passagère a interrompu une passe à la 275e photo
sur 366, jetant six minutes de travail. Le réseau était revenu la seconde
d'après. Une panne de transport n'est pas une réponse fausse — elle n'apprend
rien et se retente."""

ATTENTE_RESEAU_S = 2.0
"""Attente avant le premier réessai, doublée à chaque fois. Une coupure dure
rarement plus de quelques secondes ; quatre essais couvrent une demi-minute."""

ESSAIS_PAR_LOT = 3
"""Combien de fois un lot est redemandé quand la réponse ne tient pas.

Mesuré : à la 275e photo sur 366, le modèle a décrit une image d'un autre
lot, et l'échec a jeté vingt minutes de descriptions déjà payées. Une réponse
imparfaite est un aléa ordinaire à cette échelle — plusieurs centaines
d'appels —, pas une raison de tout perdre. On redemande le même lot ; c'est
la seule chose à faire, et elle suffit presque toujours."""

TAILLE_LOT_ORIGINAUX = 15
"""Combien de photos en pleine résolution partent dans un seul appel.

Moins qu'en vignettes : un original de 4 000 pixels de côté occupe le contexte
sans commune mesure avec une image de 512. Mesuré — vingt-cinq originaux dans
un appel, et le modèle en décrit une partie puis s'arrête.

Mais pas trop peu non plus : chaque appel réamorce l'agent, et à huit photos
par lot les quarante-cinq réamorçages portaient la passe à une heure. Quinze
est le compromis entre les deux mesures."""

TAILLE_LOT_DESCRIPTION = 25
"""Combien de photos réduites partent dans un seul appel de description.

Une description est volontairement longue. Mesuré sur un vrai voyage : une
étape comptait 187 photos une fois les doublons bruts écartés, et les
rassembler dans un seul appel dépasserait ce que la sortie du modèle peut
contenir. Ce nombre garde une large marge."""


INSTRUCTIONS_DESCRIPTION = """\
À partir des étapes définies et des photos qu'elles contiennent, écris une
table des matières où les grandes parties sont le nom des étapes, et où chaque
photo de l'étape est un élément de la partie — mais la photo est transformée
en texte : description très précise, visages, sourires, coordonnées GPS,
heure, chemin du fichier.

Chaque photo t'est annoncée par une ligne « [[identifiant]] » suivie de ses
métadonnées, juste avant l'image. Pour la désigner, reprends exactement ce qui
est entre les doubles crochets — rien avant, rien après.

L'heure, les coordonnées et le chemin te sont donnés : ne les recopie pas dans
ta description, ils seront joints automatiquement. Consacre ton texte à ce que
toi seul peux dire — ce que montre l'image.

Renseigne enfin quatre champs qui serviront à décider, plus tard, quelles
photos seront imprimées. Personne ne reverra l'image à ce moment-là : ce que
tu n'écris pas ici sera perdu.

**nature** — ce qu'est l'image en deux ou trois mots : scène de vie, portrait,
paysage, monument, détail, plat, document (panneau, cartel, plan, écran),
prise par erreur.

**personnes** — qui est là et comment : combien, proches ou passants, ce
qu'ils font, leurs expressions, s'ils sourient, s'ils regardent l'objectif, si
un visage est net et reconnaissable. Vide s'il n'y a personne.

**apporte** — ce que cette photo apporte que les autres n'apporteraient pas :
un moment, un lieu qu'on ne revoit pas ailleurs, un point de vue, une lumière,
une personne. Ce qui donnerait envie de s'arrêter sur la page.

**réserves** — ce qui plaiderait contre son impression : floue, sujet coupé,
horizon penché, contre-jour, yeux fermés, très ressemblante à une voisine de
la même série, image tournée, sujet sans intérêt pour un album. Vide si rien
ne s'y oppose.

Sois franc sur les réserves : une photo dont on n'a rien à dire de mal, alors
qu'elle est ratée, coûtera sa place à une meilleure.
"""

INSTRUCTIONS_PROPOSITION = """\
Dis ce qui ne va pas avec la table des matières actuelle, étant donné que
l'objectif est d'établir la table des matières d'un album photo familial qu'on
imprimera sur papier.

Puis propose ta table des matières. Tu peux modifier absolument tout : le
nombre de parties, leur nom, le découpage des photos entre elles, leur ordre.

Les photos sont déjà dans l'ordre du temps et y restent. Tu ne les listes
donc pas une à une : pour chaque partie, tu désignes seulement **la photo qui
l'ouvre**, et la partie court jusqu'au début de la suivante. La première
partie commence forcément à la toute première photo.

Ainsi aucune photo ne peut se perdre, et tu n'as que quelques identifiants à
écrire au lieu de plusieurs centaines.
"""


# --- Ce que le fichier dit d'une photo, sans la regarder ---------------------


def _jour(millisecondes: int) -> str:
    return datetime.fromtimestamp(millisecondes / 1000, timezone.utc).strftime("%d/%m/%Y")


def _heure(millisecondes: int) -> str:
    return datetime.fromtimestamp(millisecondes / 1000, timezone.utc).strftime("%Hh%M")


def _cadrage(photo: PhotoMeta) -> str:
    """Portrait, paysage ou carré. Décide de la place qu'une photo prendra
    dans la page, et se lit dans les dimensions sans ouvrir le fichier."""
    if not photo.width or not photo.height:
        return "format inconnu"
    if photo.width > photo.height * 1.05:
        return "paysage"
    if photo.height > photo.width * 1.05:
        return "portrait"
    return "carré"


def decrire_une_photo(photo: PhotoMeta, precedente: PhotoMeta | None = None) -> str:
    """Ce qu'on sait d'une photo sans la regarder — toutes les métadonnées.

    La date complète, pas la seule heure : une étape s'étend parfois sur
    plusieurs jours, et deux photos à « 14h32 » à un jour d'écart ne sont pas
    la même heure du voyage. La position, quand elle existe, situe la photo à
    l'intérieur même de l'étape — deux endroits peuvent se voir sans qu'un nom
    les distingue. L'écart avec la précédente distingue une rafale d'une prise
    isolée, ce qu'aucune image ne dit à elle seule. Le cadrage décide de la
    place en page. Le chemin du fichier, enfin, est ce qui permettra de
    retrouver l'original quand l'album passera à l'impression.
    """
    morceaux = [f"{_jour(photo.taken_at)} {_heure(photo.taken_at)}", _cadrage(photo)]
    if photo.width and photo.height:
        morceaux.append(f"{photo.width}×{photo.height}")
    if photo.lat is not None and photo.lon is not None:
        morceaux.append(f"position {photo.lat:.5f}, {photo.lon:.5f}")
    else:
        morceaux.append("sans position")
    morceaux.append(photo.chemin)
    if precedente is not None:
        ecart = (photo.taken_at - precedente.taken_at) / 1000
        if ecart <= 3:
            morceaux.append("même seconde que la précédente")
        elif ecart < 60:
            morceaux.append(f"{ecart:.0f} s après la précédente")
        elif ecart < 3600:
            morceaux.append(f"{ecart / 60:.0f} min après la précédente")
    return ", ".join(morceaux)


def encoder_image(chemin: Path, cote_max: int = COTE_MAX_DEFAUT) -> str:
    """Lit une image, la réduit, et l'encode en base64 JPEG."""
    from PIL import Image

    chemin = Path(chemin)
    if not chemin.is_file():
        raise FileNotFoundError(f"photo introuvable : {chemin}")

    with Image.open(chemin) as image:
        image = image.convert("RGB")
        image.thumbnail((cote_max, cote_max))
        tampon = io.BytesIO()
        image.save(tampon, format="JPEG", quality=QUALITE_JPEG)

    return base64.standard_b64encode(tampon.getvalue()).decode("ascii")


def _client_par_defaut(client: Any | None) -> Any:
    if client is not None:
        return client
    import openai

    return openai.OpenAI()


# --- La table des matières ---------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ElementDeTable:
    """Une photo devenue texte, dans la table des matières.

    La photo elle-même porte les faits — heure, position, chemin — et la
    description ce que seul un regard peut dire. Les deux restent séparés :
    faire recopier une coordonnée par le modèle, c'est risquer une
    transcription fausse là où le fichier donne la valeur exacte.
    """

    photo: PhotoMeta
    description: str
    nature: str = ""
    """Ce qu'est l'image : scène, portrait, paysage, monument, document…

    Le premier tri d'un album se fait là — un cartel de musée et une scène de
    famille ne se discutent pas de la même façon."""

    personnes: str = ""
    """Qui est sur la photo et comment. Vide s'il n'y a personne."""

    apporte: str = ""
    """Ce que cette photo apporte que les autres n'apporteraient pas.

    C'est le champ qui décide vraiment : la passe de choix travaille sur le
    texte, et sans lui elle ne pourrait que comparer des descriptions sans
    savoir laquelle est irremplaçable."""

    reserves: str = ""
    """Ce qui plaiderait contre son impression. Vide si rien ne s'y oppose."""

    def en_texte(self) -> str:
        position = (
            f"{self.photo.lat:.5f}, {self.photo.lon:.5f}"
            if self.photo.lat is not None and self.photo.lon is not None
            else "sans position"
        )
        lignes = [
            f"- [[{self.photo.id}]] — {_jour(self.photo.taken_at)} "
            f"{_heure(self.photo.taken_at)} — {position} — {self.photo.chemin}",
            f"  {self.description}",
        ]
        if self.nature.strip():
            lignes.append(f"  nature : {self.nature}")
        if self.personnes.strip():
            lignes.append(f"  personnes : {self.personnes}")
        if self.apporte.strip():
            lignes.append(f"  apporte : {self.apporte}")
        if self.reserves.strip():
            lignes.append(f"  réserves : {self.reserves}")
        return "\n".join(lignes)


@dataclasses.dataclass(frozen=True)
class Chapitre:
    """Une grande partie de la table des matières."""

    nom: str | None
    elements: list[ElementDeTable]

    def en_texte(self) -> str:
        entete = f"## {self.nom or 'sans nom'} ({len(self.elements)} photos)"
        return "\n".join([entete, *(e.en_texte() for e in self.elements)])


@dataclasses.dataclass(frozen=True)
class TableDesMatieres:
    """L'album en toutes lettres : des parties, et sous chacune ses photos.

    C'est le seul document que voit la passe suivante — les images ne
    repassent pas, leur description les remplace.
    """

    chapitres: list[Chapitre]
    critique: str = ""
    """Ce que le modèle reproche à la table dont celle-ci est issue. Vide
    pour une table qui sort de `decrire`, remplie par `proposition`."""

    def en_texte(self) -> str:
        return "\n\n".join(c.en_texte() for c in self.chapitres)

    @property
    def identifiants(self) -> list[str]:
        return [e.photo.id for c in self.chapitres for e in c.elements]

    def en_dict(self) -> dict:
        """La table sérialisable, photos comprises.

        Composer une table coûte une trentaine de minutes et de l'argent
        réel : elle doit pouvoir être relue sans être recalculée.
        """
        return {
            "critique": self.critique,
            "chapitres": [
                {
                    "nom": c.nom,
                    "elements": [
                        {
                            "description": e.description,
                            "nature": e.nature,
                            "personnes": e.personnes,
                            "apporte": e.apporte,
                            "reserves": e.reserves,
                            "photo": dataclasses.asdict(e.photo),
                        }
                        for e in c.elements
                    ],
                }
                for c in self.chapitres
            ],
        }

    @classmethod
    def depuis_dict(cls, brut: dict) -> "TableDesMatieres":
        return cls(
            chapitres=[
                Chapitre(
                    nom=c["nom"],
                    elements=[
                        ElementDeTable(
                            photo=PhotoMeta(**e["photo"]),
                            description=e["description"],
                            nature=e.get("nature", ""),
                            personnes=e.get("personnes", ""),
                            apporte=e.get("apporte", ""),
                            reserves=e.get("reserves", ""),
                        )
                        for e in c["elements"]
                    ],
                )
                for c in brut["chapitres"]
            ],
            critique=brut.get("critique", ""),
        )

    def en_etapes(self) -> list[Stage]:
        """La table relue comme un découpage : une étape par partie.

        Ce qui permet d'afficher le résultat avec les mêmes outils que le
        découpage de départ — carte, emprise, vignettes.

        Toutes les étapes ressortent en séjour : la distinction séjour/route
        venait du calcul, et le modèle a recomposé librement. La rattacher à
        des parties qu'il a redécoupées n'aurait plus de sens.
        """
        etapes = []
        for rang, chapitre in enumerate(self.chapitres):
            if not chapitre.elements:
                continue
            instants = [e.photo.taken_at for e in chapitre.elements]
            etapes.append(
                Stage(
                    rank=rang,
                    start_at=min(instants),
                    end_at=max(instants),
                    photo_ids=tuple(e.photo.id for e in chapitre.elements),
                    kind=StageKind.SEJOUR,
                    name=chapitre.nom,
                )
            )
        return [dataclasses.replace(e, rank=r) for r, e in enumerate(etapes)]


# --- Ce que le modèle rend ---------------------------------------------------


class _PhotoDite(BaseModel):
    """Ce que le modèle rend pour une photo, dans la passe de description."""

    id: str = Field(
        description="Identifiant exact, tel qu'il apparaît entre doubles crochets "
        "[[ ]] avant l'image — sans les crochets, sans rien d'autre."
    )
    description: str = Field(
        description="Description très précise de ce que montre la photo : la scène, "
        "le décor, la lumière, le cadrage. Les personnes — combien, ce qu'elles "
        "font, leurs visages, leurs expressions, si elles sourient, si elles "
        "regardent l'objectif. Longue et détaillée."
    )
    nature: str = Field(
        description="Ce qu'est cette image, en deux ou trois mots : scène de vie, "
        "portrait, paysage, monument, détail, plat, document (panneau, cartel, "
        "plan, écran), prise par erreur."
    )
    personnes: str = Field(
        description="Qui est sur la photo et comment : combien, connus ou passants, "
        "ce qu'ils font, leurs expressions, s'ils sourient, s'ils regardent "
        "l'objectif, si un visage est net et reconnaissable. Vide s'il n'y a "
        "personne."
    )
    apporte: str = Field(
        description="Ce que cette photo apporte à l'album que les autres "
        "n'apporteraient pas : un moment, un lieu qu'on ne revoit pas ailleurs, "
        "un point de vue, une lumière, une personne. Ce qui donnerait envie de "
        "s'arrêter sur la page."
    )
    reserves: str = Field(
        description="Ce qui plaiderait contre son impression : floue, sujet coupé, "
        "horizon penché, contre-jour, yeux fermés, très ressemblante à une voisine "
        "de la même série, image tournée, sujet sans intérêt pour un album. Vide "
        "si rien ne s'y oppose."
    )


class _LotDecrit(BaseModel):
    photos: list[_PhotoDite]


class _ChapitrePropose(BaseModel):
    nom: str = Field(description="Nom de la partie, tel qu'il figurera dans l'album.")
    premiere_photo: str = Field(
        description="Identifiant de la photo qui OUVRE cette partie. La partie "
        "court jusqu'au debut de la suivante — tu ne listes pas les autres."
    )


class _TableProposee(BaseModel):
    critique: str = Field(
        description="Ce qui ne va pas dans la table actuelle, pour un album "
        "familial imprimé sur papier."
    )
    chapitres: list[_ChapitrePropose]


# --- Première passe : décrire ------------------------------------------------


def construire_contenu(
    stage: Stage,
    photos: Sequence[PhotoMeta],
    images: Sequence[tuple[str, str]],
    par_chemin: bool = False,
) -> list[dict[str, Any]]:
    """Assemble le message envoyé au modèle pour un lot. Fonction pure.

    `images` est une liste de couples (identifiant, données). Les données sont
    du base64, ou un chemin de fichier quand `par_chemin` est vrai — auquel
    cas le modèle lira l'original lui-même, en pleine résolution.

    Chaque image est précédée de son identifiant entre doubles crochets :
    c'est ce qui permet au modèle de la désigner sans ambiguïté. Sans ces
    crochets, il recopie le début de la ligne — mesuré, et c'est ce qui a fait
    échouer le premier passage réel.
    """
    nature = "une journée de route" if stage.kind is StageKind.TRANSIT else "un séjour"

    entete = [
        f"Étape {stage.rank + 1} — {stage.name or 'sans nom'} ({nature}).",
        f"Du {_jour(stage.start_at)} au {_jour(stage.end_at)}, "
        f"de {_heure(stage.start_at)} à {_heure(stage.end_at)}.",
        f"{len(photos)} photos dans ce lot.",
    ]
    if photos:
        cadrages = Counter(_cadrage(photo) for photo in photos)
        entete.append(
            "Cadrages : "
            + ", ".join(f"{nombre} en {forme}" for forme, nombre in cadrages.most_common())
        )

    contenu: list[dict[str, Any]] = [{"type": "input_text", "text": "\n".join(entete)}]

    par_identifiant = {photo.id: photo for photo in photos}
    precedente: PhotoMeta | None = None
    for identifiant, donnees in images:
        photo = par_identifiant.get(identifiant)
        annonce = f"[[{identifiant}]]"
        if photo is not None:
            annonce += f" {decrire_une_photo(photo, precedente)}"
            precedente = photo
        contenu.append({"type": "input_text", "text": annonce})
        if par_chemin:
            contenu.append({"type": "input_chemin", "chemin": donnees})
        else:
            contenu.append({
                "type": "input_image",
                "image_url": f"data:image/jpeg;base64,{donnees}",
            })

    return contenu


def _sans_crochets(identifiant: str) -> str:
    """Retire les doubles crochets qu'un modèle recopie parfois.

    L'annonce dit « [[a.jpg]] » et demande de rendre « a.jpg ». Mesuré : un
    modèle rend l'un, un autre rend l'autre, et le même modèle peut varier.
    Refuser la réponse pour deux crochets serait pointilleux là où la
    correction est évidente — le garde-fou vise l'identifiant inventé, pas le
    guillemet de trop.
    """
    depouille = identifiant.strip()
    if depouille.startswith("[[") and depouille.endswith("]]"):
        return depouille[2:-2].strip()
    return depouille


def _appeler_en_insistant(client: Any, journal: Any | None = None, **arguments: Any) -> Any:
    """Appelle le modèle, en rejouant si le transport lâche.

    Une réponse fausse et une panne de réseau ne se traitent pas pareil : la
    première apprend quelque chose et se vérifie, la seconde n'apprend rien
    et se retente. Mesuré — une coupure d'une seconde a jeté six minutes de
    descriptions déjà obtenues.
    """
    attente = ATTENTE_RESEAU_S
    for essai in range(1, ESSAIS_RESEAU + 1):
        try:
            return client.responses.parse(**arguments)
        except Exception as erreur:
            transitoire = "connection" in type(erreur).__name__.lower() or isinstance(
                erreur, (ConnectionError, TimeoutError)
            )
            if not transitoire or essai == ESSAIS_RESEAU:
                raise
            if journal is not None:
                journal(
                    f"réseau interrompu ({type(erreur).__name__}), "
                    f"reprise dans {attente:.0f} s — essai {essai}/{ESSAIS_RESEAU}"
                )
            time.sleep(attente)
            attente *= 2


APPEL_MANQUE = (ValidationError, json.JSONDecodeError, AppelRate)
"""Ce qui se retente plutôt que de faire échouer la passe entière.

Une réponse hors schéma, un JSON cassé, un fournisseur sorti en erreur :
trois formes du même accident, du même ordre qu'un lot incomplet. Aucune
n'apprend quoi que ce soit sur les photos, et le fond du désaccord — une
photo jamais décrite — reste jugé ailleurs, sans indulgence.

Mesuré deux fois : une contre-oblique en trop a jeté vingt-cinq
descriptions, et un `claude` sorti en code 1 en a jeté cent soixante-sept."""


def _decrire_un_lot(
    client: Any,
    stage: Stage,
    lot: Sequence[PhotoMeta],
    par_chemin: bool,
    cote_max: int,
    journal: Any | None = None,
) -> dict[str, _PhotoDite]:
    """Décrit un lot, en ne redemandant que les photos qui manquent.

    Redemander le lot entier rejouait le même dé : mesuré sur un vrai
    passage, six photos manquaient, puis quatre, puis quatre encore, et la
    passe échouait. Ne réclamer que les absentes converge — le lot rétrécit
    à chaque tour au lieu de recommencer.

    Un appel manqué — réponse illisible, fournisseur en erreur — est traité
    comme un lot incomplet : on rejoue. C'est le même accident vu d'un autre
    côté, et le laisser remonter jetait tout ce qui avait déjà été obtenu.

    Reste strict sur le fond : une photo jamais décrite fait échouer, parce
    qu'elle disparaîtrait de l'album sans que personne ne le sache.
    """
    obtenues: dict[str, _PhotoDite] = {}
    restantes = list(lot)

    for essai in range(1, ESSAIS_PAR_LOT + 1):
        if par_chemin:
            images = [(p.id, p.chemin) for p in restantes]
        else:
            images = [(p.id, encoder_image(Path(p.chemin), cote_max)) for p in restantes]
        contenu = construire_contenu(stage, restantes, images, par_chemin)

        try:
            reponse = _appeler_en_insistant(
                client,
                model=MODELE_DESCRIPTION,
                max_output_tokens=MAX_JETONS_SORTIE,
                instructions=INSTRUCTIONS_DESCRIPTION,
                input=[{"role": "user", "content": contenu}],
                text_format=_LotDecrit,
                journal=journal,
            )
        except APPEL_MANQUE as erreur:
            if essai == ESSAIS_PAR_LOT:
                raise
            if journal is not None:
                journal(
                    f"appel manqué ({type(erreur).__name__}), lot rejoué "
                    f"— essai {essai}/{ESSAIS_PAR_LOT}"
                )
            if isinstance(erreur, AppelRate):
                # Un fournisseur qui sort en erreur a souvent besoin qu'on le
                # laisse respirer ; une réponse mal formée, non — la relancer
                # tout de suite tire simplement un autre dé.
                time.sleep(ATTENTE_RESEAU_S)
            continue

        for dite in reponse.output_parsed.photos:
            # Une description vide ne vaut rien : la photo reste à
            # redemander. Une photo hors du lot, elle, ne peut pas nuire —
            # seules les photos du lot sont relues plus bas.
            if dite.description.strip():
                obtenues[_sans_crochets(dite.id)] = dite

        restantes = [p for p in lot if p.id not in obtenues]
        if not restantes:
            return obtenues

        if journal is not None:
            journal(
                f"lot repris (essai {essai}/{ESSAIS_PAR_LOT}) : "
                f"{len(restantes)} photos à redemander, dont {restantes[0].id}"
            )

    raise ValueError(
        f"{len(restantes)} photos jamais décrites après {ESSAIS_PAR_LOT} essais, "
        f"dont {restantes[0].id}"
    )


def decrire(
    etapes: Sequence[Stage],
    photos: Sequence[PhotoMeta],
    client: Any | None = None,
    cote_max: int = COTE_MAX_DEFAUT,
    avancement: Any | None = None,
    journal: Any | None = None,
    deja: "TableDesMatieres | None" = None,
    apres_chaque_lot: Any | None = None,
) -> TableDesMatieres:
    """Des étapes et leurs photos, une table des matières où tout est texte.

    Une grosse étape part en plusieurs appels : le découpage en lots est une
    contrainte de coût, invisible depuis l'extérieur, et chaque lot est
    vérifié intégralement décrit avant d'être recollé.

    Les images partent réduites à `cote_max`, sauf si le client sait lire les
    fichiers — il reçoit alors les originaux. La différence compte pour les
    réserves : une vignette de 512 px ne permet pas de juger la netteté.

    `avancement` est appelé après chaque lot avec le nombre de photos déjà
    décrites et le total. Une passe qui dure une demi-heure sans rien dire
    est indistinguable d'une passe bloquée.

    `deja` reprend une passe interrompue : les photos qui y figurent ne sont
    pas redemandées. `apres_chaque_lot` reçoit la table partielle après
    chaque appel, pour l'écrire. Les deux vont ensemble, et c'est une leçon
    payée trois fois — chaque échec jetait tout, alors que la moitié du
    travail était faite et bonne. Ce qui est décrit l'est pour de bon.
    """
    client = _client_par_defaut(client)
    par_id = {photo.id: photo for photo in photos}
    total = sum(len(e.photo_ids) for e in etapes)

    connues: dict[str, ElementDeTable] = {}
    if deja is not None:
        connues = {
            element.photo.id: element
            for chapitre in deja.chapitres
            for element in chapitre.elements
        }
    faites = len(connues)
    if faites and journal is not None:
        journal(f"{faites} photos déjà décrites, reprises sans être redemandées")

    # Un client qui lit les fichiers reçoit les originaux, en pleine
    # résolution. C'est ce qui rend les réserves fiables : à 512 px, un
    # flou de bougé ne se voit plus, et le cadrage se juge mal.
    par_chemin = getattr(client, "lit_les_fichiers", False)

    def table_partielle() -> TableDesMatieres:
        """Ce qui est su à cet instant, dans la forme définitive."""
        return TableDesMatieres(chapitres=[
            Chapitre(
                nom=etape.name,
                elements=[
                    connues[i] for i in etape.photo_ids if i in connues
                ],
            )
            for etape in etapes
        ])

    for etape in etapes:
        siennes = [par_id[i] for i in etape.photo_ids if i in par_id]
        a_decrire = [p for p in siennes if p.id not in connues]

        taille = TAILLE_LOT_ORIGINAUX if par_chemin else TAILLE_LOT_DESCRIPTION
        for debut in range(0, len(a_decrire), taille):
            lot = a_decrire[debut : debut + taille]
            dites = _decrire_un_lot(client, etape, lot, par_chemin, cote_max, journal)
            for p in lot:
                connues[p.id] = ElementDeTable(
                    photo=p,
                    description=dites[p.id].description,
                    nature=dites[p.id].nature,
                    personnes=dites[p.id].personnes,
                    apporte=dites[p.id].apporte,
                    reserves=dites[p.id].reserves,
                )
            faites += len(lot)
            if apres_chaque_lot is not None:
                apres_chaque_lot(table_partielle())
            if avancement is not None:
                avancement(faites, total)

    return table_partielle()


# --- Seconde passe : critiquer et proposer -----------------------------------


def _verifier_proposition(proposee: _TableProposee, ordre: Sequence[str]) -> None:
    """Les coupures doivent tomber sur de vraies photos, dans l'ordre.

    Aucune photo ne peut disparaitre : une table n'est qu'une suite de
    frontieres sur une liste qui, elle, ne bouge pas. C'etait l'inverse
    avant — le modele recopiait les 366 identifiants et en oubliait huit, ce
    qui jetait vingt-huit minutes de descriptions deja obtenues.
    """
    if not proposee.chapitres:
        raise ValueError("table sans aucune partie")

    positions = {identifiant: rang for rang, identifiant in enumerate(ordre)}
    rangs = []
    for chapitre in proposee.chapitres:
        if not chapitre.nom.strip():
            raise ValueError("partie sans nom")
        ouverture = _sans_crochets(chapitre.premiere_photo)
        if ouverture not in positions:
            raise ValueError(f"photo inconnue en tete de partie : {ouverture!r}")
        rangs.append(positions[ouverture])

    if rangs[0] != 0:
        raise ValueError(
            f"la premiere partie doit commencer a la premiere photo ({ordre[0]})"
        )
    if rangs != sorted(set(rangs)):
        raise ValueError("parties dans le desordre, ou deux au meme endroit")


def proposition(
    table: TableDesMatieres, client: Any | None = None
) -> TableDesMatieres:
    """Fait critiquer la table des matières, et rend celle que le modèle propose.

    Les descriptions ne sont pas réécrites : le modèle déplace des photos
    entre les parties, le code reporte le texte déjà obtenu. C'est bien moins
    cher, et surtout ça évite qu'une description dérive d'un tour à l'autre.
    """
    client = _client_par_defaut(client)

    reponse = client.responses.parse(
        model=MODELE_PROPOSITION,
        max_output_tokens=MAX_JETONS_SORTIE,
        instructions=INSTRUCTIONS_PROPOSITION,
        input=[{"role": "user", "content": [
            {"type": "input_text", "text": table.en_texte()}
        ]}],
        text_format=_TableProposee,
    )

    proposee = reponse.output_parsed
    ordre = table.identifiants
    _verifier_proposition(proposee, ordre)

    tous = [e for c in table.chapitres for e in c.elements]
    positions = {identifiant: rang for rang, identifiant in enumerate(ordre)}
    frontieres = [
        positions[_sans_crochets(c.premiere_photo)] for c in proposee.chapitres
    ] + [len(tous)]

    return TableDesMatieres(
        chapitres=[
            Chapitre(nom=c.nom, elements=tous[debut:fin])
            for c, debut, fin in zip(proposee.chapitres, frontieres, frontieres[1:])
        ],
        critique=proposee.critique,
    )


# --- Troisième passe : choisir ce qui sera imprimé ---------------------------

MAX_PAR_CHAPITRE = 5
"""Combien de photos, au plus, un chapitre garde pour l'album.

Un album de famille se feuillette : une page par moment, pas une planche
contact. Le plancher est zéro — un chapitre qui n'a rien donné de bon n'a
rien à imprimer, et le dire est une réponse valable."""

INSTRUCTIONS_CHOIX = """\
On te donne la table des matières d'un album photo familial : des parties, et
sous chacune la description de toutes ses photos.

Choisis, pour chaque partie, **de 0 à 5 photos** — celles qui méritent d'être
imprimées.

Le nombre dépend de l'importance de la partie dans le voyage. Une journée
entière dans une ville en vaut cinq ; un simple trajet, une seule, ou aucune.
Ne remplis pas pour remplir : une partie qui n'a rien donné de bon n'imprime
rien, et c'est une réponse.

Chaque photo est accompagnée de quatre indications, écrites par qui l'a
regardée. Sers-t'en, ce sont tes seuls yeux :

- **nature** : un document — panneau, cartel, plan, écran — ne s'imprime
  qu'exceptionnellement, quel que soit le reste ;
- **personnes** : une scène où des proches sourient ou vivent quelque chose
  vaut mieux qu'un paysage vide, à qualité égale ;
- **apporte** : c'est le champ décisif. Préfère ce qui est irremplaçable à ce
  qui est simplement réussi ;
- **réserves** : un avertissement sérieux, surtout « ressemblante à une
  voisine » — dans ce cas, n'en garde qu'une.

Cherche la variété : cinq cadrages du même monument valent moins que le
monument, la rue qui y mène, et les gens devant.

Ce qui ne mérite pas d'être imprimé : les doublons et les rafales, les
cadrages manqués, le flou, les panneaux et les cartels de musée, les plans et
les documents, tout ce qui documente sans raconter.

Garde les parties dans l'ordre où on te les donne, et leurs noms tels quels :
tu ne fais que choisir. Désigne les photos par leur identifiant.
"""


class _ChapitreChoisi(BaseModel):
    nom: str = Field(description="Le nom de la partie, inchangé.")
    photos: list[str] = Field(
        description="Identifiants des photos retenues : de 0 à 5, dans l'ordre voulu."
    )


class _ChoixPropose(BaseModel):
    chapitres: list[_ChapitreChoisi]
    raison: str = Field(
        description="Une phrase : comment le nombre de photos a été réparti "
        "entre les parties."
    )


def _verifier_choix(choix: _ChoixPropose, table: TableDesMatieres) -> None:
    """Le modèle choisit, il ne restructure pas.

    Les parties restent celles de la table, dans le même ordre : cette passe
    vient après la recomposition, qui a déjà tranché la question. Et une photo
    retenue doit appartenir à sa partie — la piocher ailleurs déplacerait une
    image sans que personne l'ait décidé.
    """
    if len(choix.chapitres) != len(table.chapitres):
        raise ValueError(
            f"{len(choix.chapitres)} parties choisies pour "
            f"{len(table.chapitres)} dans la table"
        )

    for propose, origine in zip(choix.chapitres, table.chapitres):
        siennes = {e.photo.id for e in origine.elements}
        retenues = [_sans_crochets(i) for i in propose.photos]

        if len(retenues) > MAX_PAR_CHAPITRE:
            raise ValueError(
                f"« {origine.nom} » : {len(retenues)} photos retenues, "
                f"{MAX_PAR_CHAPITRE} au plus"
            )
        if len(set(retenues)) != len(retenues):
            raise ValueError(f"« {origine.nom} » : une photo retenue deux fois")

        etrangeres = set(retenues) - siennes
        if etrangeres:
            raise ValueError(
                f"« {origine.nom} » : photos venues d'ailleurs — {sorted(etrangeres)}"
            )


def choisir(
    table: TableDesMatieres, client: Any | None = None
) -> TableDesMatieres:
    """Ne garde que ce qui sera imprimé : de 0 à 5 photos par partie.

    Travaille sur les descriptions, pas sur les images : la passe précédente
    les a déjà regardées, et ce qu'elle en a écrit suffit à trancher. Un
    appel, sans image.

    Les parties vides sont conservées dans la table — savoir qu'un moment n'a
    rien donné est une information. C'est `en_etapes` qui les écarte, parce
    qu'un chapitre sans photo ne s'imprime pas.
    """
    client = _client_par_defaut(client)

    reponse = client.responses.parse(
        model=MODELE_PROPOSITION,
        max_output_tokens=MAX_JETONS_SORTIE,
        instructions=INSTRUCTIONS_CHOIX,
        input=[{"role": "user", "content": [
            {"type": "input_text", "text": table.en_texte()}
        ]}],
        text_format=_ChoixPropose,
    )

    choix = reponse.output_parsed
    _verifier_choix(choix, table)

    return TableDesMatieres(
        chapitres=[
            Chapitre(
                nom=origine.nom,
                elements=[
                    e
                    for identifiant in propose.photos
                    for e in origine.elements
                    if e.photo.id == _sans_crochets(identifiant)
                ],
            )
            for propose, origine in zip(choix.chapitres, table.chapitres)
        ],
        critique=choix.raison,
    )
