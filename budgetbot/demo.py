"""Generateur de releve bancaire d'exemple, entierement synthetique.

Aucune donnee reelle : les commercants sont des enseignes publiques, les
montants sont tires au sort avec une graine fixe (resultat reproductible), et
le fichier produit est volontairement penible a lire -- lignes de garde avant
l'en-tete, separateur ';', encodage latin-1, colonnes Debit/Credit separees,
virgule decimale, libelles bruites par des dates et des numeros de carte.

C'est exactement le genre de fichier que la detection automatique doit avaler
sans configuration. Sert aussi de banc d'essai avant d'y passer un vrai releve.
"""

from __future__ import annotations

import calendar
import random
from datetime import date, timedelta
from pathlib import Path

# (libelle, categorie attendue, montant mini, montant maxi, occurrences/mois)
COMMERCANTS = [
    ("CARREFOUR MARKET PARIS 11", "alimentation", 18, 72, 6),
    ("LIDL 4412", "alimentation", 12, 48, 3),
    ("BOULANGERIE DU COIN", "alimentation", 3, 14, 5),
    ("BIOCOOP RIVE GAUCHE", "alimentation", 15, 55, 2),
    ("SNCF CONNECT", "transport", 22, 95, 1),
    ("NAVIGO ANNUEL IDF MOBILITES", "transport", 86, 86, 1),
    ("TOTAL ACCESS STATION 8823", "transport", 35, 78, 2),
    ("UBER TRIP HELP.UBER.COM", "transport", 8, 26, 2),
    ("NETFLIX.COM", "abonnements", 13.49, 13.49, 1),
    ("SPOTIFY AB", "abonnements", 10.99, 10.99, 1),
    ("FREE MOBILE", "abonnements", 19.99, 19.99, 1),
    ("FREEBOX", "abonnements", 39.99, 39.99, 1),
    ("UGC CINE CITE", "loisirs", 11, 24, 1),
    ("UBER EATS", "loisirs", 14, 38, 3),
    ("RESTAURANT LE COMPTOIR", "loisirs", 24, 68, 2),
    ("BASIC FIT PARIS", "loisirs", 29.99, 29.99, 1),
    ("PHARMACIE CENTRALE", "sante", 7, 42, 2),
    ("DOCTOLIB CONSULT DR MARTIN", "sante", 25, 60, 1),
    ("AMAZON EU SARL", "shopping", 12, 95, 3),
    ("DECATHLON 0721", "shopping", 20, 110, 1),
    ("IKEA FRANCE", "shopping", 35, 180, 1),
    ("EDF CLIENTS PARTICULIERS", "logement", 78, 132, 1),
    ("VEOLIA EAU", "logement", 28, 44, 1),
    ("ASSURANCE HABITATION MAIF", "logement", 21.4, 21.4, 1),
    ("RETRAIT DAB LA DEFENSE", "divers", 20, 80, 2),
    ("DGFIP IMPOT REVENU", "divers", 95, 95, 1),
    # Volontairement non couvert par les regles : doit tomber en "a_classer"
    # et servir de cas d'apprentissage lors de la validation.
    ("STRIPE * KALEIDO STUDIO", None, 9, 39, 1),
    ("SARL BELLEVUE 7742", None, 14, 65, 1),
]

LIBELLE_LOYER = "VIREMENT SEPA EMIS LOYER APPARTEMENT"
LIBELLE_EPARGNE = "VIREMENT SEPA EMIS EPARGNE LIVRET A"
LIBELLE_SALAIRE = "VIR SEPA RECU SALAIRE ACME SAS"

# Part du budget logement qui part en loyer fixe ; le reste (energie, eau,
# assurance) est tire au sort puis ajuste.
PART_LOYER = 0.72

# Ou doit atterrir chaque categorie, en fraction de son budget. Le jeu de demo
# est cale sur les budgets de config.yaml pour montrer TOUS les statuts :
# du confortable au depassement franc, plutot qu'un mois uniformement rouge.
RATIOS_CIBLE = {
    "alimentation": (0.88, 1.08),   # oscille autour du budget -> ok / alerte
    "logement":     (0.93, 0.99),   # toujours juste sous le plafond -> warning
    "transport":    (0.55, 0.85),   # confortable -> ok
    "abonnements":  (0.93, 1.01),   # a la limite -> warning / alerte
    "sante":        (0.20, 0.80),   # tres variable -> ok
    "shopping":     (0.65, 1.30),   # le poste qui derape de temps en temps
    "divers":       (0.45, 0.90),   # ok
    "epargne":      (1.00, 1.00),   # objectif tenu -> ok (et non "depassement")
}

# Derive volontaire sur les loisirs : c'est la tendance que le rapport mensuel
# doit rendre visible (courbe qui monte, puis alerte au dernier mois).
DERIVE_LOISIRS = (0.62, 0.83, 1.06, 1.38)


def _mois_precedents(nb: int) -> list[tuple[int, int]]:
    """Les nb derniers mois complets, du plus ancien au plus recent."""
    aujourdhui = date.today()
    mois = []
    annee, m = aujourdhui.year, aujourdhui.month
    for _ in range(nb):
        mois.append((annee, m))
        m -= 1
        if m == 0:
            annee, m = annee - 1, 12
    return list(reversed(mois))


def _ratio_cible(categorie: str, index_mois: int, nb_mois: int,
                 alea: random.Random) -> float:
    """Fraction du budget que cette categorie doit atteindre ce mois-ci."""
    if categorie == "loisirs":
        # On etale la derive sur le nombre de mois demande.
        position = index_mois / max(1, nb_mois - 1)
        borne = (len(DERIVE_LOISIRS) - 1) * position
        bas, haut = int(borne), min(int(borne) + 1, len(DERIVE_LOISIRS) - 1)
        return DERIVE_LOISIRS[bas] + (DERIVE_LOISIRS[haut] - DERIVE_LOISIRS[bas]) * (borne - bas)
    mini, maxi = RATIOS_CIBLE.get(categorie, (0.7, 1.0))
    return alea.uniform(mini, maxi)


def generer_csv(chemin: Path, nb_mois: int = 4, graine: int = 20260911,
                config=None) -> Path:
    """Ecrit un releve d'exemple et retourne son chemin.

    Les montants sont cales sur les budgets de config.yaml, pour que le premier
    rapport montre un vrai eventail de statuts (ok, seuil atteint, depassement,
    objectif d'epargne tenu) plutot qu'un mois entierement dans le rouge.
    """
    if config is None:
        from . import configuration
        config = configuration.charger()

    alea = random.Random(graine)
    lignes: list[tuple[date, str, float]] = []

    aujourdhui = date.today()
    for index_mois, (annee, mois) in enumerate(_mois_precedents(nb_mois)):
        jours_mois = calendar.monthrange(annee, mois)[1]
        dernier_jour = jours_mois
        # Un vrai releve s'arrete a aujourd'hui : le mois en cours est partiel.
        if (annee, mois) == (aujourdhui.year, aujourdhui.month):
            dernier_jour = min(jours_mois, aujourdhui.day)
        fraction_mois = dernier_jour / jours_mois
        # Budgets EN VIGUEUR ce mois-la (un changement date ne vaut qu'a partir
        # de son mois).
        budgets = {c: b for c in config.categories
                   if (b := config.budget_mensuel(c, f"{annee}-{mois:02d}"))}

        # --- charges fixes ---------------------------------------------
        budget_logement = budgets.get("logement", 900.0)
        loyer = round(budget_logement * PART_LOYER, 2)
        epargne = round(budgets.get("epargne", 300.0)
                        * _ratio_cible("epargne", index_mois, nb_mois, alea), 2)
        salaire = round(sum(budgets.values()) * 1.12, 2) if budgets else 2480.0

        lignes.append((date(annee, mois, 2), LIBELLE_SALAIRE, salaire))
        lignes.append((date(annee, mois, 5), LIBELLE_LOYER, -loyer))
        lignes.append((date(annee, mois, 6), LIBELLE_EPARGNE, -epargne))

        # --- depenses variables, groupees par categorie -----------------
        brutes: dict[str, list[tuple[date, str, float]]] = {}
        for libelle, categorie, mini, maxi, frequence in COMMERCANTS:
            for _ in range(frequence):
                jour = alea.randint(1, dernier_jour)
                montant = round(alea.uniform(mini, maxi), 2)
                # Bruit realiste : date d'operation et numero de carte accoles
                suffixe = ""
                if alea.random() < 0.6:
                    suffixe = f" {jour:02d}/{mois:02d} CARTE {alea.randint(1000, 9999)}"
                prefixe = "CB " if alea.random() < 0.7 else "PAIEMENT CB "
                brutes.setdefault(categorie, []).append(
                    (date(annee, mois, jour), f"{prefixe}{libelle}{suffixe}", montant))

        for categorie, operations in brutes.items():
            total = sum(m for _, _, m in operations)
            # categorie None = commercants volontairement non reconnus : ils
            # doivent rester tels quels, ils servent de cas d'apprentissage.
            budget = budgets.get(categorie) if categorie else None

            if not budget or total <= 0:
                for jour, libelle, montant in operations:
                    lignes.append((jour, libelle, -montant))
                continue

            cible = budget * _ratio_cible(categorie, index_mois, nb_mois, alea)
            if categorie == "logement":
                cible = max(0.0, cible - loyer)      # le loyer est deja pose
            # Mois en cours : on n'a vecu qu'une partie du mois, donc on n'a
            # depense qu'une partie du budget. Sans ca, le rythme paraitrait
            # 3x trop rapide et la projection de fin de mois s'affolerait.
            cible *= fraction_mois
            facteur = cible / total

            for jour, libelle, montant in operations:
                lignes.append((jour, libelle, -round(montant * facteur, 2)))

    lignes.sort(key=lambda x: x[0])

    # Solde courant, uniquement pour rendre le fichier plus realiste
    solde = 1500.0
    corps = []
    for jour, libelle, montant in lignes:
        solde += montant
        debit = f"{-montant:.2f}".replace(".", ",") if montant < 0 else ""
        credit = f"{montant:.2f}".replace(".", ",") if montant > 0 else ""
        solde_fr = f"{solde:.2f}".replace(".", ",")
        corps.append(f"{jour.strftime('%d/%m/%Y')};{libelle};"
                     f"{debit};{credit};{solde_fr}")

    debut = lignes[0][0].strftime("%d/%m/%Y")
    fin = lignes[-1][0].strftime("%d/%m/%Y")

    # Lignes de garde avant l'en-tete : la detection doit les sauter toute seule.
    entete = [
        "Releve de compte - EXEMPLE SYNTHETIQUE, AUCUNE DONNEE REELLE",
        "Titulaire : COMPTE DE DEMONSTRATION",
        "Numero de compte : FR76 XXXX XXXX XXXX XXXX XXX",
        f"Periode : du {debut} au {fin}",
        "",
        "Date operation;Libelle;Debit;Credit;Solde",
    ]

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    # latin-1 + CRLF : le format le plus courant des exports bancaires francais
    chemin.write_text("\r\n".join(entete + corps) + "\r\n",
                      encoding="latin-1", newline="")
    return chemin
