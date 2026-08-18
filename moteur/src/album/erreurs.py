"""Les erreurs que les deux bords de la chaîne doivent nommer pareil.

`recit.py` ne connaît de son fournisseur qu'un objet avec `.responses.parse()`.
Il lui manquait pourtant un mot : dire qu'un appel n'a pas abouti, sans rien
savoir de qui l'a passé. Ce module ne contient que ce mot-là — il ne dépend
d'aucun fournisseur, et c'est ce qui permet aux deux de s'en servir.
"""

from __future__ import annotations


class AppelRate(RuntimeError):
    """L'appel n'a pas abouti — un accident de transport, pas un désaccord.

    Trois choses se ressemblent et se traitent pareil : le réseau qui lâche,
    la réponse illisible, et le fournisseur qui sort en erreur. Aucune
    n'apprend quoi que ce soit sur les photos, et toutes les trois se
    rejouent. Mesuré : un `claude` sorti en code 1, sans un mot sur sa sortie
    d'erreur, a jeté cent soixante-sept descriptions déjà payées.
    """
