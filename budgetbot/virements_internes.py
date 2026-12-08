"""Detection des virements entre tes propres comptes.

Un virement de ton compte Boursobank vers ton compte Revolut apparait deux fois :
-1 043,62 EUR d'un cote, +1 043,62 EUR de l'autre. Ce n'est ni une depense ni un
revenu. Compte tel quel, il gonfle les deux totaux du meme montant.

Regle d'appariement, volontairement stricte :
  * montants exactement opposes, au centime ;
  * sur deux COMPTES DIFFERENTS (un -X puis +X sur le meme compte est un
    remboursement, pas un virement) ;
  * a quelques jours d'ecart au plus (delai de traitement bancaire) ;
  * au-dessus d'un montant minimum (un -5 / +5 fortuit ne doit pas compter) ;
  * uniquement sur des lignes que le moteur n'a pas su classer (source
    "defaut" ou "ml") : une regle de config ou une regle apprise gagne toujours.

Seules les lignes encore A VALIDER sont modifiees : ce n'est qu'une proposition,
et une decision deja prise a la main n'est jamais ecrasee.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date

from . import stockage
from .budget import formater_montant
from .configuration import Config

CONFIANCE_VIREMENT = 0.90
_SOURCES_REMPLACABLES = ("defaut", "ml")


def _jours_entre(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def apparier(conn: sqlite3.Connection, config: Config) -> int:
    """Propose la categorie virement interne aux paires detectees.

    Retourne le nombre de transactions marquees.
    """
    reglages = config.virements_internes
    if not reglages.get("actif", True):
        return 0
    categorie = reglages.get("categorie", "virement_interne")
    if categorie not in config.categories:
        return 0

    fenetre = int(reglages.get("fenetre_jours", 4))
    minimum = float(reglages.get("montant_min", 10))

    lignes = conn.execute(
        "SELECT uid, date_op, montant, compte, categorie, source, statut "
        "FROM visibles WHERE ABS(montant) >= ? ORDER BY date_op, uid",
        (minimum,)).fetchall()

    def eligible(ligne) -> bool:
        """Peut porter la categorie : pas classee avec certitude, ou deja virement."""
        if ligne["categorie"] == categorie:
            return True
        return ligne["statut"] == "a_valider" and ligne["source"] in _SOURCES_REMPLACABLES

    # Index par montant en centimes, pour trouver l'oppose sans double boucle.
    par_centimes: dict[int, list] = defaultdict(list)
    for ligne in lignes:
        par_centimes[round(ligne["montant"] * 100)].append(ligne)

    deja_apparie: set[str] = set()
    marquees = 0

    for ligne in lignes:
        if ligne["uid"] in deja_apparie or not eligible(ligne):
            continue

        candidates = [
            autre for autre in par_centimes.get(-round(ligne["montant"] * 100), [])
            if autre["uid"] not in deja_apparie
            and autre["compte"] != ligne["compte"]
            and eligible(autre)
            and _jours_entre(autre["date_op"], ligne["date_op"]) <= fenetre
        ]
        if not candidates:
            continue

        # La contrepartie la plus proche dans le temps.
        autre = min(candidates, key=lambda a: _jours_entre(a["date_op"], ligne["date_op"]))
        deja_apparie.update((ligne["uid"], autre["uid"]))

        for cote, en_face in ((ligne, autre), (autre, ligne)):
            if cote["statut"] != "a_valider" or cote["categorie"] == categorie:
                continue
            stockage.maj_categorie(
                conn, cote["uid"], categorie, source="regle",
                confiance=CONFIANCE_VIREMENT, statut="a_valider",
                detail=(f"virement interne : contrepartie de "
                        f"{'+' if en_face['montant'] > 0 else '-'}"
                        f"{formater_montant(abs(en_face['montant']), config.devise)} "
                        f"le {en_face['date_op']} sur un autre compte"))
            marquees += 1

    conn.commit()
    return marquees
