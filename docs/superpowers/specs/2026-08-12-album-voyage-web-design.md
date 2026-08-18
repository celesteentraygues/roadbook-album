# Album de voyage sur le web — conception

Ce document remplace la conception mobile native du 10 août 2026. Il cadre le produit après sa
bascule en site web client/serveur, et spécifie en détail la première tranche à construire.

## 1. Le produit

Un site qui transforme les photos d'un voyage en un **album imprimé qu'on a envie de montrer et
de collectionner**, en faisant l'essentiel du travail de mise en page et en écrivant le récit.

L'utilisateur sélectionne les photos de son voyage, corrige à la marge, commande.

### Le positionnement, et ce qu'il implique

L'album n'est pas un support de photos : c'est un **objet**. On le pose sur une table basse, on
le photographie, on l'aligne sur une étagère à côté de ceux des voyages précédents. Cette
intention gouverne trois décisions qui seraient arbitraires sans elle :

- **Le dos est un élément de conception majeur.** Une collection rangée se voit de tranche.
  C'est le dos qu'on lit — « Portugal 2026 », « Islande 2027 » — et c'est lui qui fait qu'une
  rangée ressemble à une série plutôt qu'à un tas.
- **La couverture n'est pas la première page**, c'est la face qu'on photographie. Elle mérite
  sa propre composition et sa propre photo, choisie pour elle et non pour l'album.
- **Le nombre de pages est une cible, pas une conséquence.** Un dos ne se titre pas en dessous
  d'environ 5 mm de largeur, soit un plancher de pages. Un court voyage devra être aéré pour
  l'atteindre, ou assumer un dos nu.

### Ce qui distingue le produit

Deux choses, et aucune n'est le prix :

**Le récit.** Un album photo ordinaire n'a pas de mots, parce que rédiger cinquante légendes
est insupportable. Un modèle de langue qui connaît les lieux, les dates et le contenu des
images peut écrire les titres de chapitre, un paragraphe d'ouverture par étape et les légendes.
L'utilisateur corrige. Le résultat n'est pas un album mieux rempli : c'est un autre objet, un
récit de voyage illustré.

**La structuration géographique.** Les remplissages automatiques du marché sont chronologiques
et plats : ils posent les photos dans l'ordre. Découper en chapitres nommés d'après les lieux
réellement traversés est ce qui donne au livre sa forme de récit.

## 2. Périmètre de ce document

Le produit complet couvre six sous-projets indépendants :

| | Sous-projet | Entrée → sortie |
| --- | --- | --- |
| 1 | **Structuration** | photos → étapes nommées, photos scorées |
| 2 | **Récit** | étapes → titres, textes d'ouverture, légendes |
| 3 | **Mise en page** | étapes + textes + scores → document album |
| 4 | **Éditeur** | document → document corrigé par l'utilisateur |
| 5 | **Export** | document validé → images 300 dpi, couverture, dos |
| 6 | **Coquille web** | sélection, envoi, comptes, persistance |

L'impression n'est pas un sous-projet : c'est un raccord à faire sur le 5, une fois le
prestataire choisi. Voir `docs/prestataires-impression.md`.

**Ce document spécifie une tranche verticale mince** qui traverse les sous-projets 1, 3, 5 et
le strict minimum de 6, sur **une seule étape d'un seul voyage**. Elle ne produit pas un beau
produit : elle produit un objet complet, du choix des fichiers jusqu'aux images prêtes à
imprimer.

### Pourquoi une tranche plutôt qu'un sous-projet

Le risque de ce projet n'est ni algorithmique — le découpage en étapes est un problème connu —
ni technique. Il est **esthétique** : est-ce que l'objet produit donne envie d'être montré ?
C'est la seule question qui décide de la suite, et aucun sous-projet pris isolément n'y répond.
Une tranche complète, même laide sur les bords, y répond en quelques semaines.

Elle livre aussi les deux choses dont la mise en page a besoin pour être conçue pour de bon :
la parité écran/impression vérifiée sur un cas réel, et l'expérience du rendu à 300 dpi.

## 3. Principes d'architecture

### Règle 1 — le document album est une donnée, jamais une image

Le document décrit des pages, des emplacements, des photos référencées, des textes et un
gabarit. L'utilisateur le modifie, il reste structuré. L'aplatissement en images n'arrive qu'à
l'export, après validation.

Conséquence : les sous-projets 3 et 4 écrivent ce document, le 5 le lit. Aucun d'eux ne connaît
les internes des autres.

### Règle 2 — un seul moteur de mise en page pour les deux rendus

| Rendu | Où | Résolution | Rôle |
| --- | --- | --- | --- |
| Écran | Navigateur | ~100 dpi | L'utilisateur édite, c'est instantané |
| Impression | Serveur | 300 dpi + débord | Une image par page, à l'export |

Les deux doivent être d'accord. Si l'écran montre une légende sur deux lignes et l'impression
sur trois, le décalage se découvre sur le papier.

La mise en page est donc décrite **une seule fois**, en HTML et CSS : affichée telle quelle
dans le navigateur, et rendue côté serveur par un navigateur sans interface à un facteur
d'échelle de 3. Même moteur, même document, même résultat — la parité est vraie par
construction plutôt que vérifiée à la main. Format, débord et dpi ne sont que des variables de
la feuille de style, ce qui rend le profil produit du §6 facile à respecter.

### Règle 3 — le noyau algorithmique ne connaît ni le réseau ni le stockage

Découpage en étapes, médoïde et scoring prennent des métadonnées et renvoient des structures.
Ils ne lisent aucun fichier, n'écrivent en aucune base, n'appellent aucun service. Ils sont
donc exécutables hors serveur, testables sur des métadonnées fabriquées, et rejouables en
millisecondes — ce qui rend possible la calibration du §8.

### Règle 4 — les images ne remontent qu'une fois choisies

Le navigateur lit l'EXIF **en local** et n'envoie que des nombres : identifiant, horodatage,
coordonnées, dimensions. Quelques centaines de kilooctets au lieu de dizaines de gigaoctets.

Le serveur découpe alors le voyage et décide quelles photos entrent dans l'album. Seules
celles-là sont téléversées, en pleine résolution, parce que le rendu à 300 dpi en a besoin.

Ce n'est pas qu'une économie de bande passante : 8 000 photos à 4 Mo représentent 32 Go, ce
qui n'est pas une contrainte mais un mur. Et les photos écartées ne quittent jamais la machine
de l'utilisateur.

## 4. Le document album

C'est l'interface centrale du produit, et la seule structure que tous les sous-projets
partagent.

| Structure | Contenu |
| --- | --- |
| `Album` | profil produit, titre, sous-titre, pages, couverture |
| `Cover` | photo, titre, année, texte de dos |
| `Page` | rang, gabarit, emplacements remplis |
| `Slot` | position dans le gabarit, photo ou texte, recadrage |
| `PhotoRef` | identifiant, dimensions d'origine, orientation |

`Stage` — rang, bornes, photos, médoïde, nom du lieu, nature — n'appartient pas au document
album : c'est la sortie de la structuration, l'**entrée** de la mise en page. La distinction
compte : réorganiser l'album dans l'éditeur ne modifie pas le découpage en étapes dont il est
issu.

Deux propriétés sont contractuelles :

**Le rang porte l'ordre.** Deux passages au même endroit produisent deux étapes de rangs
différents, et « Lisbonne » peut apparaître deux fois dans le même album sans se confondre avec
elle-même.

**Aucune photo n'est copiée dans le document.** Le document ne porte que des références. Les
fichiers vivent ailleurs, une seule fois.

## 5. La chaîne de la tranche verticale

### 5.1 Sélection et extraction, côté navigateur

L'utilisateur désigne un dossier ou un ensemble de fichiers. Le navigateur n'a pas accès à la
pellicule — c'est une conséquence assumée de la bascule web, et le scan automatique de la
pellicule est abandonné.

Pour chaque fichier, JavaScript lit l'en-tête EXIF sans décoder l'image : horodatage,
coordonnées, dimensions. Aucune image n'est envoyée à ce stade.

**Photos sans coordonnées : exclues.** Le découpage n'utilise que les photos géolocalisées. Les
photos sans GPS d'un voyage sont majoritairement du bruit — captures d'écran de réservations,
images reçues par messagerie. L'éditeur du sous-projet 4 fournira un « ajouter une photo » qui
couvrira les cas légitimes.

### 5.2 Découpage en étapes

Les photos sont parcourues **dans l'ordre chronologique**. Une seule condition ouvre une
nouvelle étape : la photo est à plus de **D** kilomètres du représentant de l'étape courante.

**Le temps ne coupe pas.** Une nuit d'hôtel ou une journée sans photo au même endroit ne créent
pas de rupture — c'est ce qui donne à l'étape sa durée variable.

**Passe de consolidation.** Une journée de route, avec une photo tous les 50 km, produirait une
dizaine de micro-étapes. Toute suite d'étapes dont la durée est inférieure à **T_min** et le
nombre de photos inférieur à **N_min** est fusionnée en une étape de nature *transit*, nommée
d'après ses extrémités.

Le représentant d'une étape est son **médoïde** — la photo dont la somme des distances aux
autres est la plus faible — et non son centre de gravité, qu'une excursion d'une journée
tirerait au milieu de nulle part. Le médoïde est par construction un point réel, au cœur de la
concentration.

Le domicile et les voyages ne sont plus détectés : l'utilisateur désigne son voyage. Les
paramètres passent ainsi de onze à trois.

### 5.3 Nommage des lieux

**Hors périmètre de la tranche.** L'utilisateur saisit le nom du voyage, qui sert au titre, à
la couverture et au dos ; les étapes sont nommées à la main.

La conception du nommage automatique est arrêtée et consignée ici pour le sous-projet 1, parce
qu'elle a été tranchée en discussion et ne doit pas être rejouée :

**Le nommage prend le nuage de photos, pas le médoïde.** La question n'est pas « qu'y a-t-il
près du centre ? » mais « quel lieu explique le mieux ces photos ? ». Pour chaque lieu candidat
dans l'emprise de l'étape, on compte combien de photos sont à moins de quelques centaines de
mètres, et on retient le meilleur compromis entre cette couverture et la notoriété du lieu.

Le cas qui le justifie : trois jours au Mont-Saint-Michel, quatre-vingts photos serrées sur le
rocher et vingt au village. Le médoïde, qui équilibre les distances, tombe entre les deux, et
un plus-proche-voisin depuis ce point peut nommer l'étape d'après le village.

**La notoriété est pré-calculée, jamais devinée à l'exécution.** Elle se lit dans deux sources
libres : le nombre de langues dans lesquelles un lieu a un article sur Wikidata, et le nombre
d'exonymes que GeoNames lui connaît. Un lieu mondialement connu a des dizaines de versions
linguistiques, un hameau aucune. Ce signal ne demande aucun modèle, et il classe correctement
le Mont-Saint-Michel — trente habitants — devant la commune voisine, ce qu'un score fondé sur
la population ferait à l'envers.

Wikidata couvre par ailleurs les monuments, que GeoNames traite mal ; GeoNames fournit le repli
administratif — localité, puis région, puis pays.

**Un effet de bord utile :** si deux lieux candidats expliquent chacun une moitié distincte des
photos, c'est le signe que l'étape aurait dû être coupée en deux. Le paramètre D était trop
grand. Ça donne un second signal au banc de calibration.

**Le modèle de langue n'intervient qu'en départage**, sur les candidats à égalité de
couverture, où la question devient culturelle — « lequel un humain retiendrait-il ? ». Une
boucle où un modèle propose un lieu et un autre modèle juge si ce nom explique les photos a été
étudiée et écartée : un modèle ne sait pas fiablement ce qui se trouve à des coordonnées
données, et deux modèles qui se jugent l'un l'autre convergent vers *plausible*, pas vers
*correct*. Le juge est une mesure, pas un modèle.

### 5.4 Sélection des photos

**Minimale dans la tranche :** écarter les quasi-doublons évidents — photos prises à quelques
secondes et quelques mètres d'écart — et plafonner le nombre retenu par étape.

Le scoring complet appartient au sous-projet 1 : netteté par variance du laplacien, empreinte
perceptuelle pour regrouper les rafales, et le point d'extension par lequel un modèle ajoutera
visages et personnes récurrentes.

### 5.5 Mise en page

**Un seul gabarit d'étape**, dessiné pour de vrai, plus une couverture et un dos. C'est le
cœur du pari : la tranche existe pour juger ce gabarit.

Le gabarit réserve la place du texte dès sa conception. Si l'album raconte, les mots ne se
glissent pas après coup dans une grille de photos.

Contraintes que le gabarit doit respecter, détaillées au §6 : le contenu déborde sur le fond
perdu, rien d'important n'entre dans la zone de sécurité, aucune photo ne traverse le pli.

### 5.6 Rendu et export

Le document est rendu en HTML/CSS. À l'écran, tel quel. À l'export, le même HTML est ouvert
côté serveur par un navigateur sans interface, page par page, et capturé en image.

**Le facteur d'échelle se déduit, il ne se choisit pas.** Un pixel CSS vaut par convention un
96e de pouce. Viser 300 dpi impose donc un facteur de 300/96, soit 3,125 — et non 3, qui
donnerait 288 dpi et une image silencieusement sous-résolue. Ce rapport se calcule à partir du
profil produit ; il n'apparaît nulle part en dur.

Sortie : une image par page à 300 dpi avec débord, plus la couverture et le dos.

**Pourquoi une image par page et non un PDF composé.** Un PDF prêt à imprimer suppose la norme
PDF/X, un profil colorimétrique incorporé, les polices incorporées et les traits de coupe. Une
page aplatie en une seule image ramène le cahier des charges à trois nombres — format, dpi,
débord — et fonctionne chez les deux familles de prestataires : ceux à éditeur propriétaire,
qui refusent tout PDF mais acceptent une photo pleine page, et ceux à PDF, pour qui un document
dont chaque page ne contient qu'une image est bien plus simple à rendre conforme.

Le coût assumé : le texte est pixelisé — invisible à 300 dpi sur des titres, moins fin sur de
petits caractères — et la conversion en CMYK échappe au produit, donc les couleurs très
saturées peuvent glisser.

## 6. Contraintes physiques et profil produit

**Le moteur de mise en page est paramétré par un profil produit et ne comporte aucune de ces
valeurs en dur.** Supporter un nouveau prestataire devient une entrée dans une table.

| Paramètre | Rôle |
| --- | --- |
| Format de page | Dimensions du produit fini |
| Fond perdu | Débord au-delà de la coupe, typiquement 3 mm |
| Zone de sécurité | Marge intérieure où rien d'important ne doit entrer |
| Résolution | 300 dpi |
| Perte au pli | Largeur avalée par la reliure de part et d'autre du pli |
| Épaisseur du papier | Sert au calcul de la largeur de dos |
| Multiple de pages | Contrainte du prestataire, souvent 4 |
| Largeur de dos minimale | En dessous, le titre au dos est illisible |

Quatre de ces contraintes ne sont pas des détails d'export mais des **entrées de la mise en
page** :

- Le **fond perdu** décide de la taille utile d'une photo pleine page.
- La **zone de sécurité** décide où un texte peut aller.
- La **perte au pli** décide si un gabarit « photo à cheval sur la double page » est utilisable
  ou à interdire. Sans reliure à plat, une photo panoramique perd son centre — et un visage au
  milieu disparaît dans la colle.
- Le **multiple de pages** et la **largeur de dos minimale** font du nombre de pages une cible
  que l'algorithme doit atteindre, pas un résultat qu'il constate.

Aucun tirage de test n'est prévu à ce stade, par décision de l'utilisateur. Les valeurs de
départ sont donc prises dans les cahiers des charges publiés des prestataires. Le profil étant
paramétrable, un écart constaté plus tard se corrige dans la table, sans retoucher le moteur.

## 7. Paramètres et calibration

Cette section et la suivante énoncent le contrat du sous-projet 1. **La tranche verticale ne
calibre rien** : elle consomme les valeurs de départ ci-dessous telles quelles. Le banc de
mesure est un travail distinct, à mener quand de vraies pellicules seront disponibles.

Trois paramètres seulement, et aucun n'est devinable :

| Paramètre | Rôle | Valeur de départ |
| --- | --- | --- |
| **D** | Distance de rupture entre deux étapes | 15 km |
| **T_min** | Durée en dessous de laquelle une étape est candidate au transit | 3 h |
| **N_min** | Nombre de photos en dessous duquel une étape est candidate au transit | 5 |

Se tromper donne soit une seule étape « Portugal » pour deux semaines, soit quarante
micro-étapes illisibles. Ces valeurs doivent être **mesurées**.

La méthode, héritée de la conception précédente et inchangée : des jeux de référence — de
vraies pellicules réduites à leurs nombres — annotés à la main avec le découpage qu'un humain
considère juste, et une métrique qui compte les **coupures en trop** et les **fusions en trop**
par rapport à cette vérité terrain. Le noyau étant sans entrées/sorties, un balayage de
centaines de combinaisons prend quelques secondes.

Distinction à ne pas rejouer : cette règle vise les valeurs **réglables**. Une valeur connue
d'avance qu'aucune calibration n'améliorera — rayon de la Terre, tolérance de comparaison à
zéro, seuils physiques du profil produit — n'est pas un paramètre de ce type ; elle vit nommée
et commentée dans son module, jamais anonyme au milieu d'une expression.

## 8. Tests

Le noyau algorithmique se teste sur des métadonnées fabriquées : quelques photos suffisent à
prouver qu'une nuit d'hôtel ne coupe pas une étape, qu'une journée de route se consolide en
transit, ou qu'un retour à Lisbonne forme une seconde étape distincte de la première.

Deux garanties supplémentaires sont propres à ce produit :

**Les sorties figées.** Le découpage des jeux de référence est enregistré et versionné, avec
les paramètres qui l'ont produit. Un test échoue si un changement d'algorithme déplace une
étape sans qu'on l'ait voulu. Cette garantie ne dit jamais que le résultat est *juste* — c'est
le rôle de l'annotation manuelle — seulement qu'il n'a pas *changé*.

**La parité écran/impression.** Le même document rendu aux deux échelles doit produire la même
composition : mêmes coupures de ligne, mêmes cadrages. C'est ce que la règle 2 rend vrai par
construction, et ce qu'un test doit vérifier malgré tout, parce que c'est le défaut qui ne se
découvre qu'imprimé.

## 9. Limites connues

**Le scan automatique de la pellicule est perdu.** Un navigateur ne voit que les fichiers qu'on
lui désigne. Le produit passe de « il trouve tes voyages tout seul » à « sélectionne les photos
de ton voyage ». Décision assumée.

**La qualité d'impression à la demande est inégale.** Sur un produit dont toute la promesse est
l'objet, un dos mal collé ou des couleurs ternes ruinent le positionnement. Le seul remède est
de commander le même album chez plusieurs prestataires et de comparer en main. Reporté.

**Les positions GPS recyclées.** Un appareil qui réutilise une position obsolète place des
photos loin de leur lieu réel et peut fabriquer une étape fantôme. Le point (0, 0) est écarté
explicitement ; les autres cas ne sont pas traités.

**Les fuseaux horaires.** L'horodatage EXIF est une heure locale sans fuseau. Le découpage ne
compare que des durées à l'intérieur d'un même voyage, ce qui le met à l'abri ; l'affichage
d'une date devra, lui, résoudre le vrai fuseau.

**La couleur échappe au produit** avec l'export en images RGB. Maîtriser le rendu supposerait
un vrai PDF/X et une chaîne de prépresse.

## 10. Décisions restées ouvertes

**~~La pile technique~~ — tranchée le 12 août 2026 : serveur Python, navigateur TypeScript.**

Motif : la thèse du produit est l'intelligence artificielle, et l'écosystème image et modèles
vit en Python — netteté, empreintes perceptuelles, rafales, et tout ce qu'appelleront les
sous-projets 1 et 2. Payer un second langage au démarrage évite d'avoir à déménager le cœur du
produit plus tard.

Répartition :

| Où | Langage | Rôle |
| --- | --- | --- |
| Navigateur | TypeScript | Sélection des fichiers, lecture EXIF locale, éditeur |
| Serveur | Python | Découpage en étapes, médoïde, tri des photos, document album |
| Rendu d'impression | Python pilotant un navigateur sans interface | Pages à 300 dpi |

Le rendu d'impression n'est pas un point dur de ce choix : Playwright dispose de liaisons
Python de premier rang, et la mise en page reste décrite en HTML/CSS, donc indépendante du
langage qui la pilote. La règle 2 — un seul moteur pour les deux rendus — est préservée.

Conséquence sur le noyau : il n'est plus partagé entre navigateur et serveur. Le navigateur ne
fait que lire l'EXIF et afficher ; tout l'algorithmique vit côté serveur, en un seul
exemplaire.

**Le prestataire d'impression**, et avec lui les valeurs réelles du profil produit. Voir
`docs/prestataires-impression.md`, dont le premier point à vérifier est si le catalogue de
Gelato contient réellement des albums reliés aux formats visés.

**La longueur cible d'un album**, qui découle de la largeur de dos minimale et décide si
l'algorithme doit aérer les courts voyages.

## 11. Ce qui est abandonné de la conception précédente

Consigné pour que personne ne le repropose sans savoir qu'il a été écarté.

| Abandonné | Raison |
| --- | --- |
| Natif Swift et Kotlin | Bascule en site web |
| Détection du domicile, détection des voyages | L'utilisateur désigne son voyage |
| Adaptateurs PhotoKit et MediaStore | Plus d'accès à la pellicule |
| Zéro appel réseau, traitement local | Architecture client/serveur assumée |
| IA embarquée sur l'appareil | Le serveur lève la contrainte |
| `pipeline-swift` — 4 commits, 16 tests | À réécrire, pas à traduire ; retiré du dépôt depuis |

La première itération Swift et les plans de la version mobile ont été retirés
du dépôt public : ils décrivaient une architecture abandonnée, et le noyau
algorithmique vit désormais dans `moteur/`.
