# Prestataires d'impression — note de veille

Note prise le 12 août 2026, à vérifier avant tout engagement : les catalogues et les API
bougent vite. Rien ici n'est tranché, c'est une liste de départ.

## Ce qu'on cherche

Le produit est un album de voyage vendu comme **objet à collectionner**, aligné sur une
étagère. Les critères de choix, dans cet ordre :

1. **API d'impression à la demande** — commande passée par le serveur, sans intervention.
2. **Livre relié** au catalogue, pas seulement affiches et cartes.
3. **Dos imprimable et lisible** — c'est ce qu'on voit d'une collection rangée. Contrainte
   dure : la largeur du dos vaut le nombre de pages × l'épaisseur du papier. En dessous
   d'environ 5 mm, le titre au dos devient illisible ou refusé.
4. **Production locale** — impression dans le pays de livraison. Décide du délai (le marché
   est saisonnier, tout se joue avant Noël) et évite les droits et la TVA à l'import.
5. **Qualité constante d'un tirage à l'autre** — une collection dépareillée casse le produit.
6. Cahier des charges documenté : format, fonds perdus, dpi, profil colorimétrique.

## Candidats

| Prestataire | Profil | À vérifier |
| --- | --- | --- |
| **Peecho** | Conçu pour l'impression à la demande de publications, API, base européenne. Orienté livre et magazine. | Formats d'album photo, options de reliure et de couverture |
| **Lulu** | Impression de livres à la demande, API, réseau mondial, spécifications bien documentées. | Qualité photo réelle, papier disponible |
| **Blurb** | Spécialiste historique du livre photo, réputation de qualité, API existante. | Conditions et coût de l'API, marge possible |
| **Gelato** | Réseau d'impression locale dans de nombreux pays, bonne API. Très fort sur affiche, carte, textile. | **Le livre relié est-il vraiment au catalogue, et à quels formats ?** |
| **Cloudprinter** | Agrégateur : une API, un réseau d'imprimeurs partenaires en Europe. | Cohérence de qualité entre imprimeurs du réseau |
| **Cewe** | Le concurrent, mais dispose aussi d'une activité de production pour partenaires. | Existence et conditions réelles d'une offre en marque blanche |
| **Saal Digital, WhiteWall** | Haut de gamme photo en Europe, qualité reconnue. | API probablement absente — à confirmer, sinon hors jeu |
| **Imprimeur local** | Devis, offset au-delà d'un certain volume. | Ne vaut qu'avec du stock, donc pas au démarrage |

## Points de vigilance

**Le catalogue Gelato.** C'est le prestataire cité en premier dans la discussion, mais son
point fort est l'affiche et le textile. Vérifier la couverture réelle du livre relié **avant**
de bâtir le profil produit dessus.

**Le seuil de pages.** Si le dos titré est un élément de conception — et il l'est, puisque
c'est ce qu'on voit d'une collection —, alors le nombre de pages devient une **cible** de la
mise en page, pas une conséquence du nombre de photos. Un court voyage devra être aéré pour
atteindre le seuil, ou assumer un dos nu.

**La reliure à plat.** Une photo à cheval sur une double page perd son centre dans le pli,
sauf reliure à plat, qui coûte plus cher et n'est pas partout au catalogue. Ce choix décide si
les gabarits « photo pleine double page » sont utilisables.

**Le test qui tranche.** Commander le même album chez deux ou trois prestataires et les
comparer en main : qualité du dos, tenue de la reliure, fidélité des couleurs, épaisseur
ressentie. Quelques dizaines d'euros, et ça décide d'un choix structurant.

## Rappel de la contrainte de conception

Le moteur de mise en page est paramétré par un **profil produit** — format, fonds perdus, dpi,
marges, largeur de dos — et ne comporte aucune de ces valeurs en dur. Changer de prestataire
doit être une entrée dans une table, pas une réécriture.
