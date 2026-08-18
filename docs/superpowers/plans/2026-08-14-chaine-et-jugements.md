# Chaîne de structuration et jugements du modèle

> Document unique de suivi. Remplace le plan du 12 août, retiré du dépôt,
> qui décrivait une architecture abandonnée.

**But :** d'un dossier de photos à la table des matières d'un album de voyage —
étapes découpées, lieux nommés, photos triées, textes écrits.

**Où :** `moteur/` est le projet Python, `album` le paquet importable.
`python -m album.cli DOSSIER --lieux lieux.sqlite`

**État :** tâches 1 à 15 faites, 16 à 22 restantes (19 écartée). 170 tests.

---

## Le principe

Le code **mesure**, le modèle **juge**, le code **vérifie le jugement**.

Aucune de ces trois choses n'empiète sur les autres. Le découpage ne sait pas
qu'une randonnée forme un tout, qu'un GPS décroche en montagne, qu'une journée
dans une capitale contient trois visites : il découpe sur ce qu'il mesure et
s'arrête là. En regard, aucun jugement n'est appliqué sans qu'un contrôle
mécanique l'ait accepté — un nom vient toujours de la base, une photo écartée
porte toujours une raison, une coupure tombe toujours sur une photo réelle.

## L'ordre des passes, et pourquoi il est celui-là

```
 déterministe   découpage          distance seule ; le temps ne coupe jamais
 déterministe   nommage            couverture × notoriété — un point de départ
 modèle         identification     nom critiqué + terrain vu
 modèle         jugement du découpage   fusions, scissions, renommages, transits
 déterministe   recollage          deux voisines homonymes n'en font qu'une
 modèle         sélection          qualité, cadrage, doublons
 modèle         écriture           titre, ouverture, légendes
 modèle         critique           relit les légendes (optionnel)
```

**Nommer avant de juger le découpage n'est pas un détail d'ordonnancement.**
Une étape que le calcul laisse sans nom devient « les falaises de Slieve
League » une fois ses photos regardées — et c'est cette correction-là qui rend
évident qu'elle n'en fait qu'une avec sa voisine.

Conséquence heureuse : puisque l'identification regarde déjà les photos, elle
en rapporte le terrain en une ligne. Le juge du découpage travaille alors sur
du **texte seul**, ce qui le rend presque gratuit.

**Les deux jugements n'ont pas la même granularité.** Le premier est local — une
étape, ses candidats, ses photos. Le second est global — toutes les étapes
comparées entre elles. Ils ne peuvent pas tenir dans un appel.

**Trier et écrire sont deux attentions.** Trier demande de comparer des prises
entre elles ; écrire demande de regarder ce qui reste.

## Décisions qui ne se rouvrent pas sans raison

**Le temps ne coupe jamais.** Une nuit d'hôtel ou une journée sans photo au
même endroit ne créent pas de rupture.

**Le nom vient du modèle, pas du calcul.** Le nommage déterministe est un
point de départ, que le modèle critique en regardant les photos. Il n'est pas
enfermé dans les candidats : une ville n'y figure jamais, son point GeoNames
étant à des kilomètres de ses photos. Un contrôle d'existence contre la base a
été essayé puis retiré — il rejetait « Donegal Town ».

**Aucune étape ne ressort sans nom.** Le calcul ne repasse pas derrière le
jugement, donc une étape que le modèle laisse anonyme le resterait. Le nom est
un titre de chapitre : deux ou trois mots, sans parenthèses ni comté.

**La notoriété se mesure sans modèle** : le nombre de langues dans lesquelles
un lieu porte un nom. Donegal en a 42, l'hôtel voisin zéro.

**Cinq classes GeoNames** : P localités, S monuments, **T reliefs**, L parcs,
H eau. Sans T, une falaise n'existe pas — Slieve League était sans nom.

**Les foyers décrivent, ils ne prescrivent pas.** Plusieurs lieux dans une
étape ne veulent pas dire qu'elle aurait dû être coupée : une ville en a
plusieurs par nature.

**Aucune photo ne disparaît en silence.** Un transit effacé rejoint l'étape
précédente — sauf s'il en est trop loin : le vol du retour avait donné 761 km
d'étendue à une étape dublinoise. Une photo écartée porte une raison.

---

# Tâches faites

## 1. Paquet Python, types et paramètres
`types.py`, `params.py` — `LatLon`, `PhotoMeta`, `Stage`, `Lieu`, et les trois
seuils du découpage en un seul endroit. Commit `b788cea`.

## 2. Géométrie
`geo.py` — distance de Haversine, centroïde, emprise, et `photos_situees` qui
est le point d'entrée unique : photos géolocalisées, ordonnées, départagées par
`(taken_at, id)`. Commit `21c235c`.

## 3. Découpage en étapes
`stages.py` — une étape s'ouvre quand une photo s'éloigne du centroïde courant
de plus de D. Les micro-étapes se consolident en transits. Commit `bfb89ad`.

## 4. Lecture EXIF d'un dossier
`exif.py` — exiftool en sous-processus, `-j -n -r`. La date est lue comme de
l'UTC délibérément : le découpage ne compare que des durées, et cette
convention le met à l'abri des sauts de fuseau. Commit `5b779b9`.

## 5. Base de lieux GeoNames
`lieux.py` et `outils/construire_lieux.py` — dump GeoNames vers SQLite, hors
ligne, une fois. Recherche par emprise élargie d'une marge : on photographie un
monument depuis l'extérieur. Commits `ada66f9`, `e057dfc`.

## 6. Nommage par couverture × notoriété
`nommage.py` — on ne cherche pas ce qui est près d'un point, on cherche quel
lieu explique le plus de photos, puis on préfère le plus notoire. Commit
`aa94bb1`.

## 7. Foyers avec leurs plages de photos
`nommage.foyers` — les lieux distincts d'une étape, chacun avec la tranche de
photos qu'il explique. Retenus par recouvrement : un candidat qui redit le
précédent n'est pas un foyer. Commit `1ed6af8`.

## 8. Ligne de commande
`cli.py` — dossier → découpage → nommage → JSON. Dégrade proprement : sans base
de lieux les étapes restent sans nom, sans clé pas de révision.
`depuis_un_dossier(Path)` donne les étapes depuis un interpréteur. Commits
`048a217` à `628d4fc`.

## 9. Identification : nom critiqué et terrain vu
`recit.identifier` — le modèle regarde quelques aperçus, critique le nom du
calcul, et décrit le terrain en une ligne. Chaque photo part avec son heure,
son cadrage et son écart avec la précédente — une rafale ne se voit pas sur
une image seule. Commits `2309e1d`, `6ebaddb`.

## 10. Jugement du découpage
`recit.reviser` — fusions, **scissions**, **renommages**, effacement des
transits sans intérêt. Sur du texte seul. La scission se décide sur la
distance, jamais sur le nombre de lieux : le premier prompt en faisait
« l'indice le plus fort » et Dublin s'est fait couper en deux.
`verifier_revision` refuse les rangs inconnus, non consécutifs, repris deux
fois, une coupure sur la première photo ou hors de l'étape, un compte de noms
faux, l'effacement d'un séjour, et **toute étape laissée sans nom**. Commits
`1ed6af8`, `b7f053e`, `9759600`, `6ebaddb`.

## 11. Après le jugement, plus de renommage
`cli._recoller` — essayé, puis retiré : le calcul relancé après le jugement
remettait « Kilmainham Gaol » là où le juge avait écrit « Dublin ». Les foyers
restent recalculés, eux — ils décrivent, ils ne nomment pas. Commits
`b7f053e`, `49e603e`, `89691e6`.

## 12. Recollage des étapes homonymes
`stages.recoller_les_homonymes` — si la base, interrogée sur deux rectangles
distincts, rend deux fois le même nom, les deux étapes désignent le même lieu.
Règle mécanique. Filet d'une scission trop zélée. Commit `68c269e`.

## 13. Sélection sur la qualité
`recit.selectionner` — rafales et quasi-doublons, cadrage manqué, flou,
captures d'écran. Chaque photo écartée porte une raison en trois mots.
`verifier_selection` exige que toute photo ressorte d'un côté ou de l'autre.
**Écrit et testé, mais pas encore branché — voir tâche 16.** Commit `2309e1d`.

## 14. Écriture
`recit.ecrire` — ne nomme plus, ne trie plus : titre, ouverture, une légende
par photo. Commit `2309e1d`.

## 15. Critique des légendes
`recit.critiquer` — relit en regardant les photos, pour repérer ce qui n'est
pas dans l'image : un monument nommé mais absent, un plat identifié à tort.
Optionnel, double le coût en images. Commit `81c09b4`.

---

# Tâches restantes

## 16. Brancher la sélection dans la chaîne

**Le trou le plus voyant.** `selectionner` existe, tient cinq mutations, et
n'est pas dans le chemin d'exécution : `cli.py` appelle l'écriture sur toutes
les photos d'une étape.

**Fichiers :** modifier `moteur/src/album/cli.py`, tester dans
`moteur/tests/test_cli.py`.

- [ ] **1. Écrire le test qui échoue**

```python
def test_l_ecriture_ne_recoit_que_les_photos_retenues(monkeypatch):
    # La sélection est une passe à part : ce qu'elle écarte ne doit pas
    # ressortir dans les légendes.
    vues = []
    monkeypatch.setattr(cli.recit, "selectionner", lambda s, p, n, **k:
        recit.Selection(retenues=[p[0].id],
                        ecartees=[recit.PhotoEcartee(id=q.id, raison="rafale")
                                  for q in p[1:]]))
    monkeypatch.setattr(cli.recit, "ecrire", lambda s, p, n, m, **k:
        vues.append([q.id for q in p]) or FAUX_RECIT)
    ...
    assert vues[0] == [premiere_photo]
```

- [ ] **2. Lancer, constater l'échec** —
      `pytest tests/test_cli.py -k retenues -v`

- [ ] **3. Écrire la fonction**

```python
def raconter_les_etapes(
    decoupage: Decoupage, noms: Sequence[str | None], mode: recit.Mode
) -> list[tuple[recit.Selection, recit.RecitEtape]]:
    """Trie puis écrit chaque étape. Deux appels par étape, dans cet ordre.

    L'écriture ne reçoit que les photos retenues : elle n'a pas à connaître
    celles qui ont été écartées, et les lui montrer inviterait à les
    commenter.
    """
    resultat = []
    for etape, nom in zip(decoupage.etapes, noms):
        photos = decoupage.photos_de(etape)
        selection = recit.selectionner(etape, photos, nom)
        gardees = [p for p in photos if p.id in set(selection.retenues)]
        resultat.append((selection, recit.ecrire(etape, gardees, nom, mode)))
    return resultat
```

- [ ] **4.** Ajouter `--recit {aucun,metadonnees,photos}` à `main`, brancher
      après le recollage.
- [ ] **5.** Émettre dans le JSON : `photos_retenues`, `photos_ecartees` avec
      leurs raisons, `titre`, `ouverture`, `legendes`.
- [ ] **6.** Vérifier par mutation : retirer le filtrage `gardees` doit tuer le
      test. Si rien ne meurt, le test ne prouve rien.
- [ ] **7. Commit** — `Branche la selection entre le jugement et l'ecriture`

## 17. Faire tourner la chaîne une fois pour de vrai

**Bloquée : aucune clé exportée.** Six passes écrites, zéro appel réseau. Tout
est éprouvé par des clients factices, ce qui prouve la forme et rien du fond.

- [ ] Révoquer la clé collée dans le chat le 14 août, en créer une autre,
      `export OPENAI_API_KEY=…`
- [ ] `python -m album.cli ~/Ireland --lieux lieux.sqlite --reviser --recit photos`
- [ ] Consigner ici ce que le juge propose sur les étapes 2, 3 et 4 — la
      randonnée de Slieve League. **C'est l'hypothèse centrale de toute
      l'architecture, et elle n'est pas vérifiée.**
- [ ] Noter le coût réel d'un voyage.

**Les tâches 18 et 20 dépendent de celle-ci** : l'une n'a rien à mesurer,
l'autre doublerait une chose dont on ignore la valeur.

## 18. Métrique scissions / fusions

Sans elle, on sait que la chaîne ne plante pas ; on ne sait pas si elle est
bonne. Les vérifications contrôlent la forme, jamais le fond : un modèle qui
garde quarante photos médiocres passe tous les contrôles.

**Fichiers :** créer `moteur/src/album/metrics.py` et son test.

```python
def comparer(obtenu: Sequence[Stage], attendu: Sequence[Stage]) -> Ecart:
    """Compte les scissions et les fusions qui séparent deux découpages.

    Une scission : deux photos ensemble dans `attendu`, séparées dans
    `obtenu`. Une fusion : l'inverse. Se calcule sur les paires de photos,
    ce qui rend la mesure indépendante des rangs et des noms.
    """
```

- [ ] Annoter à la main le découpage attendu d'un vrai voyage.
- [ ] Mesurer le découpage déterministe seul.
- [ ] Mesurer après jugement. **La différence est la seule preuve que le
      jugement sert à quelque chose.**

## 19. Reproductibilité — écartée

Deux exécutions sur les mêmes photos donnent des albums différents ; on a vu
une même étape s'appeler successivement « Château de Donegal », rien,
« Donegal », puis « Donegal Castle (Donegal, comté de Donegal, Irlande) ».

**Décidé le 15 août : on ne s'en occupe pas.** À rouvrir seulement si l'usage
la rend gênante — typiquement quand une personne relancera après avoir ajouté
trois photos et verra son album changer sous elle.

## 20. Boucle de second jugement

Rejuger après le renommage : les noms du second tour sont meilleurs que ceux
que le modèle estime au moment de couper, et de meilleurs noms font de
meilleurs jugements — le même argument qu'à la passe d'identification, une
fois de plus.

Trois conditions, sans lesquelles ça tourne mal :

- [ ] arrêt quand la révision revient vide, et jamais plus de deux tours,
      sinon le modèle fusionne, le renommage change les noms, il rescinde, et
      ça oscille ;
- [ ] ne ré-identifier que les étapes dont l'ensemble de photos a changé —
      c'est la passe qui coûte des images ;
- [ ] accepter que chaque tour rende la sortie moins reproductible, ce qui
      aggrave la tâche 19.

Différée d'un commun accord jusqu'après la tâche 17. Le signal gratuit — deux
voisines homonymes — est déjà fait (tâche 12).

## 21. Doublons bruts — arbitrage en attente

Un appareil qui enregistre chaque prise en JPEG **et** en brut produit deux
fichiers pour une photo : **278 sur 567** dans le dossier d'Irlande. Aucun
filtre ne les écarte. La sélection les verra comme des doublons et devra les
trier, ce qui coûte deux fois le prix en images.

- [ ] Trancher : les écarter à la lecture, ou les laisser au modèle.

## 22. Point d'arrêt pour la personne

Exigence posée en conception : la personne doit pouvoir corriger l'album. Les
raisons d'écart sont produites, mais rien ne les lit et rien ne permet de
revenir sur un choix. À concevoir quand la chaîne aura tourné.

---

## Hors de ce document

**La mise en page et l'impression** — plan gelé, hors dépôt. Le profil
produit (format, fonds perdus, largeur de dos) y est paramétré, jamais en
dur.
