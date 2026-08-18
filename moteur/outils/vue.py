"""Vue web locale : le découpage sur une carte, et la chaîne au complet.

Outil de mise au point, hors du paquet — rien ici n'entre dans le produit.
Un tableau de nombres ne dit pas si un découpage est juste ; une carte le
dit d'un coup d'œil, parce que l'erreur typique est géographique : deux
étapes au même endroit, ou une étape qui en mélange deux. Quand aucune photo
n'est géolocalisée, une frise chronologique remplace la carte.

    python outils/vue.py ~/Photos/Irlande --lieux lieux.sqlite

`--table` puis `--choisir` déroulent les trois passes du récit et affichent
la table des matières obtenue ; `--depuis` la relit sans rien rappeler.

Le serveur n'écoute que sur la boucle locale et ne sort jamais les photos
de la machine. Les vignettes sont fabriquées à la demande : le dossier
d'origine n'est jamais servi tel quel.
"""

from __future__ import annotations

import argparse
import dataclasses
import http.server
import io
import json
import socketserver
import threading
import time
import webbrowser
from datetime import datetime, timezone
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from album import geo, lieux as module_lieux
from album import recit
from album.cli import Decoupage, depuis_un_dossier, nommer_les_etapes
from album.nommage import Nommage
from album.params import HEURE_MS, PARAMS_DEFAUT, StageParams

HOTE = "127.0.0.1"
"""Boucle locale seulement. Ces photos sont privées : rien n'écoute sur le
réseau, même sur un réseau de confiance."""

PORT_DEFAUT = 8137

COTE_VIGNETTE = 320
"""Côté maximal d'une vignette, en pixels. Assez pour reconnaître une photo
dans une grille, assez petit pour en charger des centaines."""

QUALITE_VIGNETTE = 75

VIGNETTES_EN_CACHE = 512
"""Nombre de vignettes gardées en mémoire. Au-delà, les plus anciennes sont
refabriquées à la demande."""

EXTENSIONS_AFFICHABLES = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff"})
"""Formats que Pillow ouvre sans greffon. Les bruts — DNG, ARW, CR2 — sont
listés mais pas vignettés : ils doublent presque toujours un JPEG."""


def _instant(millisecondes: int) -> str:
    """L'EXIF est lu comme de l'UTC, délibérément : ce qui s'affiche ici est
    donc l'heure locale de la prise de vue."""
    return datetime.fromtimestamp(millisecondes / 1000, timezone.utc).strftime(
        "%d/%m %H:%M"
    )


def en_donnees(
    decoupage: Decoupage,
    params: StageParams,
    nommages: Sequence[Nommage | None] | None = None,
    table: "recit.TableDesMatieres | None" = None,
) -> dict:
    """Tout ce dont la page a besoin, en un seul document.

    Chaque photo porte sa position : c'est le nuage, et non le seul centre,
    qui montre si une étape est cohérente.
    """
    if nommages is None:
        nommages = [None] * len(decoupage.etapes)

    etapes = []
    for etape, nommage in zip(decoupage.etapes, nommages):
        siennes = list(decoupage.photos_de(etape))
        situees = geo.photos_situees(siennes)
        positions = [p.pos for p in situees]
        # Un dossier sans aucune géolocalisation n'a ni centre ni emprise, et
        # ce n'est pas une erreur : le découpage s'y est fait sur le temps.
        centre = geo.centroide(positions) if positions else None
        coins = geo.emprise(positions) if positions else None

        etapes.append(
            {
                "rang": etape.rank,
                "nature": etape.kind.value,
                "nom": etape.name or (nommage.nom if nommage else None),
                "debut": _instant(etape.start_at),
                "fin": _instant(etape.end_at),
                "debut_ms": etape.start_at,
                "fin_ms": etape.end_at,
                "heures": round((etape.end_at - etape.start_at) / HEURE_MS, 1),
                "centre": [centre.lat, centre.lon] if centre else None,
                "emprise": (
                    [[coins[0].lat, coins[0].lon], [coins[1].lat, coins[1].lon]]
                    if coins else None
                ),
                "etendue_km": round(geo.distance_km(*coins), 1) if coins else None,
                # Sans position, ce sont toutes les photos de l'étape qu'on
                # montre : les filtrer sur la géolocalisation les ferait
                # toutes disparaître.
                "photos": [
                    {
                        "id": photo.id,
                        "lat": photo.lat,
                        "lon": photo.lon,
                        "instant": _instant(photo.taken_at),
                        "affichable": Path(photo.id).suffix.lower()
                        in EXTENSIONS_AFFICHABLES,
                    }
                    for photo in ([p.photo for p in situees] if positions else siennes)
                ],
            }
        )

    return {
        "parametres": {
            "distance_de_rupture_km": params.break_distance_km,
            "duree_minimale_h": params.min_duration_ms / HEURE_MS,
            "photos_minimales": params.min_photos,
            "rupture_temps_h": params.rupture_temps_ms / HEURE_MS,
        },
        "photos_lues": len(decoupage.photos),
        "photos_sans_position": decoupage.sans_position,
        "etapes": etapes,
        # La table des matières, quand elle a été composée : c'est elle qu'on
        # vient regarder, la carte n'étant plus que le contexte.
        "table": None if table is None else {
            "critique": table.critique,
            "chapitres": [
                {
                    "nom": c.nom,
                    "elements": [
                        {
                            "id": e.photo.id,
                            "instant": _instant(e.photo.taken_at),
                            "position": (
                                f"{e.photo.lat:.5f}, {e.photo.lon:.5f}"
                                if e.photo.lat is not None and e.photo.lon is not None
                                else None
                            ),
                            "chemin": e.photo.chemin,
                            "description": e.description,
                            "nature": e.nature,
                            "personnes": e.personnes,
                            "apporte": e.apporte,
                            "reserves": e.reserves,
                            "affichable": Path(e.photo.id).suffix.lower()
                            in EXTENSIONS_AFFICHABLES,
                        }
                        for e in c.elements
                    ],
                }
                for c in table.chapitres
            ],
        },
    }


def _servante(decoupage: Decoupage, donnees: dict) -> type:
    """Fabrique le gestionnaire HTTP, fermé sur le découpage à servir.

    Les chemins servis sont ceux du découpage et rien d'autre : un
    identifiant absent du dossier lu ne peut pas être demandé, ce qui ferme
    la question de la traversée de répertoire.
    """
    chemins = {photo.id: Path(photo.chemin) for photo in decoupage.photos}
    corps_json = json.dumps(donnees, ensure_ascii=False).encode("utf-8")

    @lru_cache(maxsize=VIGNETTES_EN_CACHE)
    def vignette(identifiant: str) -> bytes | None:
        chemin = chemins.get(identifiant)
        if chemin is None or Path(identifiant).suffix.lower() not in EXTENSIONS_AFFICHABLES:
            return None
        try:
            from PIL import Image, ImageOps

            with Image.open(chemin) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((COTE_VIGNETTE, COTE_VIGNETTE))
                tampon = io.BytesIO()
                image.convert("RGB").save(
                    tampon, format="JPEG", quality=QUALITE_VIGNETTE
                )
                return tampon.getvalue()
        except OSError:
            # Fichier illisible ou format non pris en charge : la grille
            # affichera un cadre vide plutôt que de casser la page.
            return None

    class Servante(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — imposé par la classe mère
            adresse = urlparse(self.path)

            if adresse.path == "/":
                return self._repondre(PAGE.encode("utf-8"), "text/html; charset=utf-8")

            if adresse.path == "/donnees.json":
                return self._repondre(corps_json, "application/json; charset=utf-8")

            if adresse.path == "/vignette":
                identifiants = parse_qs(adresse.query).get("id", [])
                image = vignette(identifiants[0]) if identifiants else None
                if image is None:
                    self.send_error(404)
                    return
                return self._repondre(image, "image/jpeg")

            self.send_error(404)

        def _repondre(self, corps: bytes, type_de_contenu: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", type_de_contenu)
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *_args) -> None:
            """Silence : une grille de vignettes produit des centaines de
            lignes qui noient le message utile."""

    return Servante


PAGE = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Découpage en étapes</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
  :root { --fond:#14161a; --panneau:#1c1f26; --trait:#2a2f3a; --texte:#e6e8ec;
          --doux:#9aa3b2; --accent:#6ea8fe; }
  * { box-sizing:border-box; }
  body { margin:0; height:100vh; display:flex; font:14px/1.5 system-ui, sans-serif;
         background:var(--fond); color:var(--texte); }
  #panneau { width:340px; flex:none; overflow-y:auto; border-right:1px solid var(--trait);
             background:var(--panneau); }
  #entete { padding:16px; border-bottom:1px solid var(--trait); }
  #entete h1 { margin:0 0 4px; font-size:15px; font-weight:600; }
  #entete p { margin:0; color:var(--doux); font-size:12px; }
  .etape { padding:12px 16px; border-bottom:1px solid var(--trait); cursor:pointer; }
  .etape:hover { background:#232733; }
  .etape.active { background:#232733; box-shadow:inset 3px 0 0 var(--puce,var(--accent)); }
  .titre { display:flex; align-items:center; gap:8px; font-weight:600; }
  .puce { width:10px; height:10px; border-radius:50%; flex:none; }
  .transit { font-size:11px; text-transform:uppercase; letter-spacing:.05em;
             color:#f0b429; border:1px solid #6b5320; border-radius:3px; padding:0 4px; }
  .detail { color:var(--doux); font-size:12px; margin-top:3px; }
  .rang { font-size:11px; text-transform:uppercase; letter-spacing:.06em; opacity:.7; }
  #droite { flex:1; display:flex; flex-direction:column; min-width:0; }
  #carte { flex:1; min-height:0; background:#0f1115; }
  #frise { flex:1; min-height:0; overflow-y:auto; background:#0f1115; padding:18px 20px; }
  #frise h2 { font:600 13px system-ui; color:var(--doux); margin:0 0 4px;
              text-transform:uppercase; letter-spacing:.06em; }
  #frise .note { font:12px system-ui; color:var(--doux); margin:0 0 16px; line-height:1.5; }
  .jour { display:flex; align-items:center; gap:10px; margin-bottom:7px; cursor:pointer; }
  .jour:hover .barre { filter:brightness(1.35); }
  .jour .date { flex:0 0 96px; font:600 12px system-ui; color:var(--texte); }
  .jour .piste { flex:1; position:relative; height:26px; background:#161a21; border-radius:4px; }
  .jour .barre { position:absolute; top:0; bottom:0; border-radius:4px; opacity:.85;
                 display:flex; align-items:center; padding:0 8px; overflow:hidden; }
  .jour .barre span { font:600 11px system-ui; color:#0f1115; white-space:nowrap; }
  .jour .compte { flex:0 0 68px; text-align:right; font:12px system-ui; color:var(--doux); }
  .jour.actif .piste { outline:2px solid var(--texte); outline-offset:2px; }
  #grille { height:230px; flex:none; overflow-y:auto; padding:10px;
            border-top:1px solid var(--trait); display:flex; flex-wrap:wrap;
            gap:6px; align-content:flex-start; }
  #grille img { height:104px; border-radius:3px; background:#232733; }
  #grille .absente { height:104px; width:78px; border-radius:3px; background:#232733;
                     display:flex; align-items:center; justify-content:center;
                     color:var(--doux); font-size:10px; text-align:center; padding:4px; }
  #vide { color:var(--doux); padding:8px; }
  #table { position:fixed; inset:0; overflow-y:auto; background:var(--fond);
           padding:32px 40px 80px; z-index:1000; }
  #table h2 { font-size:20px; margin:32px 0 4px; color:var(--texte);
              border-bottom:1px solid var(--trait); padding-bottom:8px; }
  #critique { background:var(--panneau); border-left:3px solid var(--accent);
              padding:14px 18px; margin-bottom:8px; color:var(--texte);
              font-size:13px; line-height:1.6; white-space:pre-wrap; }
  .entree { display:flex; gap:14px; padding:12px 0;
            border-bottom:1px solid var(--trait); }
  .entree img { width:230px; height:172px; object-fit:cover; border-radius:4px;
                background:#232733; flex:none; }
  .entree .absente { width:230px; height:172px; border-radius:4px;
                     background:#232733; flex:none; }
  .entree .texte { flex:1; min-width:0; }
  .entree .meta { color:var(--doux); font-size:11px; margin-bottom:4px;
                  font-family:ui-monospace, monospace; word-break:break-all; }
  .entree .desc { font-size:13px; line-height:1.55; }
  .nature { display:inline-block; margin-right:8px; padding:1px 7px; border-radius:3px;
            background:#2a2f3a; color:#9aa3b2; font:600 11px system-ui; }
  .champ { font-size:12px; margin-top:5px; color:var(--doux); line-height:1.5; }
  .champ b { color:var(--texte); font-weight:600; margin-right:5px; }
  .apporte b { color:#7fe0b0; }
  .reserves b { color:#f0b429; }
  #bascule { position:fixed; right:18px; bottom:18px; z-index:1001;
             background:var(--accent); color:#101216; border:0; border-radius:6px;
             padding:10px 16px; font:600 13px system-ui; cursor:pointer; }
  .leaflet-popup-content { font:12px system-ui, sans-serif; }
</style>
</head>
<body>
  <div id="panneau">
    <div id="entete"><h1>Découpage en étapes</h1><p id="resume"></p></div>
    <div id="liste"></div>
  </div>
  <div id="droite">
    <div id="carte"></div>
    <div id="frise" hidden></div>
    <div id="grille"><span id="vide">Choisissez une étape pour voir ses photos.</span></div>
  </div>
  <div id="table" hidden>
    <div id="critique"></div>
    <div id="chapitres"></div>
  </div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const COULEURS = ['#6ea8fe','#5cd6a9','#f0b429','#f2789f','#b79bff',
                  '#4dd0e1','#ff9e6d','#a3d977','#e57373','#7986cb'];

fetch('donnees.json').then(r => r.json()).then(demarrer);

function demarrer(donnees) {
  const aucunePosition = donnees.photos_sans_position === donnees.photos_lues;
  document.getElementById('resume').textContent = aucunePosition
    ? `${donnees.photos_lues} photos, aucune géolocalisée — ${donnees.etapes.length} étapes, `
      + `rupture après ${donnees.parametres.rupture_temps_h} h sans photo`
    : `${donnees.photos_lues} photos, dont ${donnees.photos_sans_position} sans position — `
      + `${donnees.etapes.length} étapes, rupture à ${donnees.parametres.distance_de_rupture_km} km`;

  if (donnees.table) afficherLaTable(donnees.table);

  // Sans une seule position, il n'y a pas de carte à dessiner. Le découpage
  // s'est fait sur le temps : c'est le temps qu'on montre.
  const situe = donnees.etapes.some(e => e.centre);
  if (!situe) return afficherLaFrise(donnees);

  const carte = L.map('carte', { zoomControl:true });
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    { maxZoom:19, attribution:'© OpenStreetMap' }).addTo(carte);

  const groupes = [];
  const tousLesPoints = [];

  donnees.etapes.forEach((etape, indice) => {
    const couleur = COULEURS[indice % COULEURS.length];
    const groupe = L.layerGroup().addTo(carte);

    // Chaque photo est un point : c'est le nuage qui montre si une étape
    // tient ensemble, pas son centre.
    etape.photos.forEach(photo => {
      L.circleMarker([photo.lat, photo.lon], {
        radius:4, color:couleur, weight:1, fillColor:couleur, fillOpacity:.55
      }).bindPopup(`<b>${photo.id}</b><br>${photo.instant}`).addTo(groupe);
      tousLesPoints.push([photo.lat, photo.lon]);
    });

    L.circleMarker(etape.centre, {
      radius:11, color:'#fff', weight:2, fillColor:couleur, fillOpacity:.95
    }).bindPopup(
      `<b>Étape ${etape.rang + 1}</b> — ${etape.nature}<br>`
      + `${etape.debut} → ${etape.fin}<br>`
      + `${etape.photos.length} photos, étendue ${etape.etendue_km} km`
    ).addTo(groupe);

    groupes.push(groupe);
    ajouterAuPanneau(etape, indice, couleur, carte);
  });

  // Le fil du voyage, dans l'ordre des étapes.
  L.polyline(donnees.etapes.map(e => e.centre),
    { color:'#8894a8', weight:2, opacity:.7, dashArray:'5,6' }).addTo(carte);

  carte.fitBounds(L.latLngBounds(tousLesPoints).pad(0.15));
  window._carte = carte;
  window._etapes = donnees.etapes;
}

function afficherLaFrise(donnees) {
  document.getElementById('carte').hidden = true;
  const frise = document.getElementById('frise');
  frise.hidden = false;

  const debut = Math.min(...donnees.etapes.map(e => e.debut_ms));
  const fin = Math.max(...donnees.etapes.map(e => e.fin_ms));
  const JOUR = 24 * 3600 * 1000;

  frise.innerHTML = '<h2>Le fil des journées</h2>'
    + '<p class="note">Aucune photo de ce dossier ne porte de coordonnées : '
    + 'la géolocalisation était coupée dans l\'appareil. Les étapes sont donc '
    + 'découpées sur les silences — une rupture au-delà de six heures sans '
    + 'photo. Chaque barre est une étape, placée à son heure dans la journée.</p>';

  donnees.etapes.forEach((etape, indice) => {
    const couleur = COULEURS[indice % COULEURS.length];
    // Position de la barre dans la journée : minuit à minuit, pour qu'un
    // matin et un soir ne se ressemblent pas.
    const jour = Math.floor(etape.debut_ms / JOUR) * JOUR;
    const gauche = (etape.debut_ms - jour) / JOUR * 100;
    const largeur = Math.max((etape.fin_ms - etape.debut_ms) / JOUR * 100, 3);

    const ligne = document.createElement('div');
    ligne.className = 'jour';
    ligne.innerHTML =
      `<div class="date">${etape.debut.split(' ')[0]}</div>`
      + `<div class="piste"><div class="barre" style="left:${gauche}%;`
      + `width:${largeur}%;background:${couleur}">`
      + `<span>${etape.nom || ('Étape ' + (etape.rang + 1))}</span></div></div>`
      + `<div class="compte">${etape.photos.length} photos</div>`;
    ligne.onclick = () => {
      document.querySelectorAll('.jour').forEach(j => j.classList.remove('actif'));
      ligne.classList.add('actif');
      afficherLesPhotos(etape);
    };
    frise.appendChild(ligne);
    ajouterAuPanneau(etape, indice, couleur, null);
  });

  window._etapes = donnees.etapes;
}


function afficherLaTable(table) {
  document.getElementById('critique').textContent =
    'Ce que le modèle reproche au découpage : ' + table.critique;

  const conteneur = document.getElementById('chapitres');
  table.chapitres.forEach(chapitre => {
    const titre = document.createElement('h2');
    titre.textContent = `${chapitre.nom} — ${chapitre.elements.length} photos`;
    conteneur.appendChild(titre);

    chapitre.elements.forEach(element => {
      const entree = document.createElement('div');
      entree.className = 'entree';
      const vignette = element.affichable
        ? `<img loading="lazy" src="vignette?id=${encodeURIComponent(element.id)}">`
        : `<div class="absente"></div>`;
      const nature = element.nature
        ? `<span class="nature">${element.nature}</span>` : '';
      entree.innerHTML = vignette
        + `<div class="texte">`
        + `<div class="meta">${nature}${element.id} · ${element.instant}`
        + (element.position ? ` · ${element.position}` : ' · sans position')
        + ` · ${element.chemin}</div>`
        + `<div class="desc">${element.description}</div>`
        + (element.personnes ? `<div class="champ"><b>personnes</b> ${element.personnes}</div>` : '')
        + (element.apporte ? `<div class="champ apporte"><b>apporte</b> ${element.apporte}</div>` : '')
        + (element.reserves ? `<div class="champ reserves"><b>réserves</b> ${element.reserves}</div>` : '')
        + `</div>`;
      conteneur.appendChild(entree);
    });
  });

  const bouton = document.createElement('button');
  bouton.id = 'bascule';
  bouton.textContent = 'Voir la carte';
  const panneau = document.getElementById('table');
  panneau.hidden = false;
  bouton.onclick = () => {
    panneau.hidden = !panneau.hidden;
    bouton.textContent = panneau.hidden ? 'Voir la table' : 'Voir la carte';
  };
  document.body.appendChild(bouton);
}

function ajouterAuPanneau(etape, indice, couleur, carte) {
  const bloc = document.createElement('div');
  bloc.className = 'etape';
  bloc.style.setProperty('--puce', couleur);
  bloc.innerHTML =
    `<div class="titre"><span class="puce" style="background:${couleur}"></span>`
    + `${etape.nom || '(sans nom)'}`
    + (etape.nature === 'transit' ? ' <span class="transit">transit</span>' : '')
    + `</div>`
    + `<div class="detail rang">étape ${etape.rang + 1}</div>`
    + `<div class="detail">${etape.debut} → ${etape.fin} &nbsp;·&nbsp; ${etape.heures} h</div>`
    + `<div class="detail">${etape.photos.length} photos`
    + (etape.etendue_km !== null ? ` &nbsp;·&nbsp; étendue ${etape.etendue_km} km` : '')
    + `</div>`
    + (etape.centre
        ? `<div class="detail">${etape.centre[0].toFixed(4)}, ${etape.centre[1].toFixed(4)}</div>`
        : `<div class="detail">sans position</div>`);

  bloc.onclick = () => {
    document.querySelectorAll('.etape').forEach(e => e.classList.remove('active'));
    bloc.classList.add('active');
    // Pas de carte à recadrer quand le dossier n'a aucune coordonnée.
    if (carte) carte.fitBounds(L.latLngBounds(etape.emprise).pad(0.4));
    afficherLesPhotos(etape);
  };
  document.getElementById('liste').appendChild(bloc);
}

function afficherLesPhotos(etape) {
  const grille = document.getElementById('grille');
  grille.innerHTML = '';
  etape.photos.forEach(photo => {
    if (photo.affichable) {
      const image = document.createElement('img');
      image.loading = 'lazy';
      image.src = 'vignette?id=' + encodeURIComponent(photo.id);
      image.title = photo.id + '\\n' + photo.instant;
      grille.appendChild(image);
    } else {
      const cadre = document.createElement('div');
      cadre.className = 'absente';
      cadre.textContent = photo.id.split('.').pop().toUpperCase();
      cadre.title = photo.id + ' — format brut, non affiché';
      grille.appendChild(cadre);
    }
  });
}
</script>
</body>
</html>
"""


def servir(
    decoupage: Decoupage,
    params: StageParams,
    nommages: Sequence[Nommage | None] | None = None,
    table: "recit.TableDesMatieres | None" = None,
    port: int = PORT_DEFAUT,
    ouvrir: bool = True,
) -> None:
    """Sert la vue jusqu'à l'interruption."""
    donnees = en_donnees(decoupage, params, nommages, table)

    class Serveur(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    with Serveur((HOTE, port), _servante(decoupage, donnees)) as serveur:
        adresse = f"http://{HOTE}:{port}/"
        print(f"Vue du découpage sur {adresse}")
        print("Ctrl-C pour arrêter.")
        if ouvrir:
            threading.Timer(0.5, lambda: webbrowser.open(adresse)).start()
        try:
            serveur.serve_forever()
        except KeyboardInterrupt:
            print("\nArrêté.")


def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(
        description="Affiche le découpage d'un dossier de photos dans un navigateur."
    )
    analyseur.add_argument("dossier", type=Path, help="Dossier de photos.")
    analyseur.add_argument(
        "--distance",
        type=float,
        default=PARAMS_DEFAUT.break_distance_km,
        metavar="KM",
        help=f"Distance de rupture (défaut : {PARAMS_DEFAUT.break_distance_km}).",
    )
    analyseur.add_argument(
        "--lieux",
        type=Path,
        metavar="CHEMIN",
        help="Base de lieux SQLite. Sans elle, les étapes restent sans nom.",
    )
    analyseur.add_argument(
        "--table",
        action="store_true",
        help="Décrit toutes les photos, fait critiquer et recomposer la table "
        "des matières, puis l'affiche. Requiert OPENAI_API_KEY. Compter une "
        "trentaine de minutes pour quelques centaines de photos.",
    )
    analyseur.add_argument(
        "--choisir",
        action="store_true",
        help="Ne garde que les photos à imprimer : de 0 à 5 par partie, selon "
        "l'importance de la partie dans le voyage.",
    )
    analyseur.add_argument(
        "--client",
        choices=["openai", "claude"],
        default="openai",
        help="Par quelle voie parler au modèle. « claude » passe par la ligne "
        "de commande Claude Code : le modèle lit les fichiers avec son propre "
        "outillage, ce qui donne des descriptions plus fines, mais chaque lot "
        "prend environ deux fois plus de temps.",
    )
    analyseur.add_argument(
        "--modele",
        metavar="NOM",
        help="Modèle à employer pour décrire, quand --client claude est choisi.",
    )
    analyseur.add_argument(
        "--enregistrer",
        type=Path,
        metavar="CHEMIN",
        help="Écrit la table composée, pour pouvoir la revoir sans la refaire.",
    )
    analyseur.add_argument(
        "--depuis",
        type=Path,
        metavar="CHEMIN",
        help="Relit une table déjà composée au lieu de rappeler le modèle.",
    )
    analyseur.add_argument("--port", type=int, default=PORT_DEFAUT)
    analyseur.add_argument(
        "--sans-navigateur", action="store_true", help="N'ouvre pas le navigateur."
    )
    arguments = analyseur.parse_args(argv)

    params = dataclasses.replace(PARAMS_DEFAUT, break_distance_km=arguments.distance)

    print(f"Lecture de {arguments.dossier}…", flush=True)
    decoupage = depuis_un_dossier(arguments.dossier, params)
    print(f"  {len(decoupage.photos)} photos, {len(decoupage.etapes)} étapes.")

    if not decoupage.etapes:
        print("  Aucune photo géolocalisée : rien à montrer.")
        return 1

    nommages = None
    if arguments.lieux and arguments.lieux.is_file():
        base = module_lieux.BaseLieux(arguments.lieux)
        try:
            nommages = nommer_les_etapes(decoupage, base)
            nommes = sum(1 for n in nommages if n and n.nom)
            print(f"  {nommes} étapes nommées sur {len(decoupage.etapes)}.")
        finally:
            base.fermer()

    table = None
    if arguments.depuis:
        table = recit.TableDesMatieres.depuis_dict(
            json.loads(arguments.depuis.read_text(encoding="utf-8"))
        )
        print(f"Table relue depuis {arguments.depuis} — aucun appel au modèle.")
        if arguments.choisir:
            table = _choisir(table, arguments.client)
    elif arguments.table:
        table = _composer(
            decoupage, nommages, arguments.client, arguments.modele,
            arguments.enregistrer,
        )
        if arguments.choisir:
            table = _choisir(table, arguments.client)
        if arguments.enregistrer:
            arguments.enregistrer.write_text(
                json.dumps(table.en_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"  table enregistrée dans {arguments.enregistrer}")

    if table is not None:
        # La carte, le panneau et les vignettes doivent parler du résultat,
        # pas du découpage de départ que le modèle vient de recomposer.
        decoupage = dataclasses.replace(decoupage, etapes=table.en_etapes())
        nommages = None

    servir(
        decoupage, params, nommages, table, arguments.port,
        not arguments.sans_navigateur,
    )
    return 0


def _choisir(table, voie="openai"):
    """Ne garde que ce qui sera imprimé, et dit ce qui a été écarté."""
    print("Choix des photos à imprimer…", flush=True)
    dire = lambda message: print(f"  {message}", flush=True)
    avant = len(table.identifiants)
    album = recit.choisir(table, client=_client_jugement(voie, dire))
    print(f"  {len(album.identifiants)} photos retenues sur {avant}.")
    print(f"  {album.critique}")
    for chapitre in album.chapitres:
        print(f"    {chapitre.nom} — {len(chapitre.elements)} photos")
    return album


def _client(voie, modele, journal):
    """Le client à injecter, ou `None` pour laisser `recit` prendre le sien.

    `recit.py` ne connaît de son fournisseur qu'un objet avec
    `.responses.parse()`. Changer de voie ne change donc rien au module — le
    point d'injection est celui-là même qui sert aux tests.
    """
    if voie != "claude":
        return None

    from album.client_claude import ClientClaudeCode, MODELE_DEFAUT

    return ClientClaudeCode(modele=modele or MODELE_DEFAUT, journal=journal)


def _client_jugement(voie, journal):
    """Le client des deux passes de jugement — critique, puis choix.

    Séparé de celui qui décrit : décrire, c'est du constat répété sur des
    images, et le plus petit modèle y suffit. Critiquer une table des
    matières et choisir ce qu'on imprime, c'est un avis rendu une fois, sans
    aucune image. On y met le modèle le plus capable.
    """
    if voie != "claude":
        return None

    from album.client_claude import ClientClaudeCode, MODELE_JUGEMENT

    return ClientClaudeCode(modele=MODELE_JUGEMENT, journal=journal)


def _composer(decoupage, nommages, voie="openai", modele=None, sauvegarde=None):
    """Décrit toutes les photos, puis fait recomposer la table des matières.

    Les deux appels que le module `recit` expose, et rien d'autre : d'abord
    l'état des lieux, ensuite ce qu'un second regard en ferait.
    """
    etapes = [
        dataclasses.replace(etape, name=nommage.nom if nommage else None)
        for etape, nommage in zip(decoupage.etapes, nommages or [None] * len(decoupage.etapes))
    ]

    # Reprise d'une passe interrompue. Trois passages de suite sont tombés à
    # mi-chemin ; ce qui a été décrit une fois n'est plus redemandé.
    brouillon = sauvegarde.with_suffix(".descriptions.json") if sauvegarde else None
    deja = None
    if brouillon is not None and brouillon.exists():
        deja = recit.TableDesMatieres.depuis_dict(
            json.loads(brouillon.read_text(encoding="utf-8"))
        )
        print(f"Reprise depuis {brouillon} — {len(deja.identifiants)} photos déjà décrites.")

    def enregistrer_au_vol(table):
        brouillon.write_text(
            json.dumps(table.en_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    total = sum(len(e.photo_ids) for e in etapes)
    print(f"Description des {total} photos — c'est la passe longue…", flush=True)
    debut = time.time()
    depart = len(deja.identifiants) if deja else 0

    def avancement(faites, sur):
        ecoule = time.time() - debut
        # Le temps restant se calcule sur ce que CETTE passe a décrit : les
        # photos reprises n'ont rien coûté, les compter fausserait tout.
        neuves = faites - depart
        reste = ecoule / neuves * (sur - faites) if neuves else 0
        print(
            f"  {faites}/{sur} photos décrites — {ecoule/60:.0f} min écoulées, "
            f"environ {reste/60:.0f} min restantes",
            flush=True,
        )

    dire = lambda message: print(f"  {message}", flush=True)
    table = recit.decrire(
        etapes, decoupage.photos,
        client=_client(voie, modele, dire),
        avancement=avancement,
        journal=dire,
        deja=deja,
        apres_chaque_lot=enregistrer_au_vol if brouillon is not None else None,
    )
    print(f"  {len(table.identifiants)} photos décrites.", flush=True)

    if brouillon is not None:
        enregistrer_au_vol(table)
        print(f"  descriptions enregistrées dans {brouillon}", flush=True)

    print("Critique et recomposition de la table…", flush=True)
    nouvelle = recit.proposition(table, client=_client_jugement(voie, dire))
    print(f"  {len(nouvelle.chapitres)} parties proposées.")
    print(f"  critique : {nouvelle.critique}")
    return nouvelle


if __name__ == "__main__":
    raise SystemExit(main())
