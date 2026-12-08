"""Agregation mensuelle, comparaison au budget, alertes et tendances.

Convention : en base, montant negatif = depense. Ici on raisonne en depense
POSITIVE (plus lisible), calculee comme -somme(montant) sur la categorie.
Un remboursement (montant positif dans une categorie de depense) vient donc
naturellement en deduction du realise, ce qui est le comportement attendu.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Sequence

from .configuration import CATEGORIE_DEFAUT, MOIS_VALIDE, Config

STATUT_OK = "ok"
STATUT_WARNING = "warning"
STATUT_ALERTE = "alerte"
STATUT_HORS_BUDGET = "hors_budget"

# En dessous de ce nombre de jours ecoules, extrapoler la fin de mois n'a pas
# de sens : on n'affiche simplement pas de projection.
JOURS_MINI_PROJECTION = 7

# Espace ORDINAIRE, pas insecable : l'insecable s'affiche mal dans la console
# Windows. Le non-retour-a-la-ligne des montants est gere en CSS (td.n).
_ESPACE_FINE = " "


def formater_montant(valeur: float | None, devise: str = "",
                     decimales: int = 2) -> str:
    """Montant a la francaise : virgule decimale, milliers separes.

    Python formate 1234.5 en "1,234.50" ; ici on veut "1 234,50".
    """
    if valeur is None:
        return "—"
    # Arrondi puis "+ 0.0" : un -0.0 (ou -0.001) s'afficherait « -0,00 ».
    valeur = round(float(valeur), decimales) + 0.0
    texte = f"{valeur:,.{decimales}f}"
    entier, _, fraction = texte.partition(".")
    entier = entier.replace(",", _ESPACE_FINE)
    nombre = f"{entier},{fraction}" if fraction else entier
    return f"{nombre}{_ESPACE_FINE}{devise}" if devise else nombre


MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
           "août", "septembre", "octobre", "novembre", "décembre"]


def libelle_mois(mois: str) -> str:
    return f"{MOIS_FR[int(mois[5:7]) - 1]} {mois[:4]}"


_ORDRE_GRAVITE = {STATUT_ALERTE: 0, STATUT_WARNING: 1,
                  STATUT_HORS_BUDGET: 2, STATUT_OK: 3}


@dataclass
class LigneBudget:
    categorie: str
    libelle: str
    couleur: str
    realise: float
    budget: float | None
    ratio: float | None                 # realise / budget
    statut: str
    reste: float | None
    nb_transactions: int
    projection: float | None = None     # depense estimee en fin de mois
    ratio_projection: float | None = None
    mois_precedent: float | None = None
    moyenne_3_mois: float | None = None
    # Pour l'epargne, le budget est un OBJECTIF A ATTEINDRE, pas un plafond a
    # ne pas franchir : les seuils sont inverses et le vocabulaire change.
    est_objectif: bool = False
    # Budget qui ne couvre qu'une partie de la periode (cree ou retire en cours
    # de route) : (mois avec budget, mois de la periode), et ce qui a ete depense
    # CES mois-la. C'est a cela que le budget est compare, pas au total.
    couverture: tuple[int, int] | None = None
    realise_budgete: float | None = None

    @property
    def realise_compare(self) -> float:
        """Le realise mis en regard du budget (ratio, reste, « X sur Y »)."""
        return self.realise if self.realise_budgete is None else self.realise_budgete

    @property
    def variation_m1(self) -> float | None:
        """Variation en % vs le mois precedent (None si non comparable)."""
        if self.mois_precedent is None or self.mois_precedent == 0:
            return None
        return (self.realise - self.mois_precedent) / self.mois_precedent

    @property
    def en_derive(self) -> bool:
        """Depassement effectif, ou trajectoire qui y mene."""
        return self.statut in (STATUT_WARNING, STATUT_ALERTE)


@dataclass
class SyntheseMois:
    mois: str
    lignes: list[LigneBudget] = field(default_factory=list)
    total_depenses: float = 0.0
    total_revenus: float = 0.0
    total_epargne: float = 0.0          # versements nets (objectif d'epargne)
    # Part des retraits d'epargne au-dela du capital verse : un vrai gain,
    # deja inclus dans total_revenus. Voir suivi_epargne.
    gains_epargne: float = 0.0
    total_budget: float = 0.0
    nb_transactions: int = 0
    nb_a_valider: int = 0
    nb_a_classer: int = 0
    nb_virements_internes: int = 0      # exclus de tous les totaux
    # Montants SIGNES (entree +, sortie -) de ce qui est exclu des totaux :
    net_a_classer: float = 0.0
    net_virements_internes: float = 0.0
    # Somme brute de toutes les operations COMPTEES : ce qui est reellement entre
    # moins sorti sur les comptes importes. Sert de verite pour le rapprochement.
    flux_reel: float = 0.0
    # Operations que tu as decochees (« Compter ») : affichees, exclues de tout.
    nb_non_comptees: int = 0
    net_non_comptees: float = 0.0
    # Categories de type revenu dont les sorties depassent les entrees :
    # [(cle, montant net sorti)]. Presque toujours une erreur de type.
    revenus_negatifs: list = field(default_factory=list)
    est_mois_en_cours: bool = False
    libelle: str = ""                   # "septembre 2026", "année 2026"...
    nb_mois: int = 1                    # mois couverts (budgets multiplies d'autant)
    periode: "Periode | None" = None
    jours_ecoules: int = 0
    jours_total: int = 0

    @property
    def solde(self) -> float:
        """Excedent (positif) ou deficit (negatif) : revenus - depenses.

        L'epargne n'y entre pas : placer 3 500 n'est pas les perdre, les reprendre
        n'est pas un revenu. Seul le gain (retrait au-dela du capital verse) compte,
        et il est deja dans total_revenus.
        Ce n'est PAS le solde bancaire. Identite verifiee :
            flux_reel = solde + apport_epargne + net_virements_internes
        (le non classe est compte : ses sorties en depenses, ses entrees en
        revenus, en attendant d'etre classe).
        """
        return self.total_revenus - self.total_depenses

    @property
    def apport_epargne(self) -> float:
        """Capital d'epargne deplace, comme sur le releve : + = capital repris vers
        tes comptes, - = argent place. Hors excedent.

        Le gain d'un retrait n'y est pas (il est dans les revenus). total_epargne
        garde le sens inverse (versements nets) : c'est lui que compare un
        objectif de placement.
        """
        return -self.total_epargne - self.gains_epargne

    @property
    def taux_epargne(self) -> float | None:
        if self.total_revenus <= 0:
            return None
        return self.total_epargne / self.total_revenus

    def alertes(self) -> list[LigneBudget]:
        """Lignes en warning ou alerte, les plus graves d'abord."""
        en_derive = [l for l in self.lignes if l.en_derive]
        return sorted(en_derive,
                      key=lambda l: (_ORDRE_GRAVITE[l.statut], -(l.ratio or 0)))

    def lignes_triees(self) -> list[LigneBudget]:
        return sorted(self.lignes, key=lambda l: -l.realise)


# ---------------------------------------------------------------------------
def _mois_precedent(mois: str, recul: int = 1) -> str:
    annee, m = int(mois[:4]), int(mois[5:7])
    total = annee * 12 + (m - 1) - recul
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def mois_courant() -> str:
    return date.today().strftime("%Y-%m")


def entrees_sorties(conn: sqlite3.Connection, liste_mois: Sequence[str],
                    categorie: str) -> tuple[float, float]:
    """(entrees, sorties) BRUTES d'une categorie, chacune positive. Pour le non
    classe : un salaire non classe est un revenu, pas une « depense negative »."""
    liste = list(liste_mois)
    if not liste:
        return 0.0, 0.0
    marques = ",".join("?" * len(liste))
    row = conn.execute(
        "SELECT SUM(CASE WHEN montant > 0 THEN montant ELSE 0 END) entrees, "
        "-SUM(CASE WHEN montant < 0 THEN montant ELSE 0 END) sorties FROM comptees "
        f"WHERE categorie = ? AND mois IN ({marques})", [categorie, *liste]).fetchone()
    return float(row["entrees"] or 0.0), float(row["sorties"] or 0.0)


@dataclass
class SuiviEpargne:
    """Capital et gains de chaque categorie d'epargne, depuis le premier releve."""
    gains: dict[tuple[str, str], float] = field(default_factory=dict)  # (mois, cle)
    capital: dict[str, float] = field(default_factory=dict)            # restant, par cle
    verse: dict[str, float] = field(default_factory=dict)
    retire: dict[str, float] = field(default_factory=dict)

    def gains_sur(self, liste_mois: Sequence[str], cle: str | None = None) -> float:
        mois = set(liste_mois)
        return round(sum(v for (m, c), v in self.gains.items()
                         if m in mois and (cle is None or c == cle)), 2)


def suivi_epargne(conn: sqlite3.Connection, config: Config) -> SuiviEpargne:
    """Rejoue, dans l'ordre des dates, les versements et retraits de chaque
    categorie d'epargne.

    Un versement augmente le capital. Un retrait reprend d'abord du capital (rien
    n'est compte : c'est ton argent qui revient) ; seule la part qui depasse le
    capital restant est un gain, compte dans les revenus du mois du retrait.
    Retirer 2 000 sur 3 500 places : 0 de gain, 1 500 de capital restant.
    Retirer ensuite 1 600 : 1 500 de capital, 100 de gain.

    Le capital part de `capital_initial` (Reglages) : ce qui etait deja place
    avant le premier releve importe. Meme jour : versements d'abord.
    """
    suivi = SuiviEpargne()
    cles = [c for c in config.categories if config.type_categorie(c) == "epargne"]
    if not cles:
        return suivi
    for cle in cles:
        suivi.capital[cle] = config.capital_initial(cle)
        suivi.verse[cle] = suivi.retire[cle] = 0.0
    marques = ",".join("?" * len(cles))
    for r in conn.execute(
            f"SELECT categorie, mois, montant FROM comptees WHERE categorie IN ({marques}) "
            "ORDER BY date_op, montant, uid", cles).fetchall():
        cle, montant = r["categorie"], float(r["montant"] or 0.0)
        if montant < 0:
            suivi.capital[cle] += -montant
            suivi.verse[cle] += -montant
            continue
        suivi.retire[cle] += montant
        repris = min(montant, suivi.capital[cle])
        suivi.capital[cle] -= repris
        gain = montant - repris
        if gain >= 0.005:
            suivi.gains[(r["mois"], cle)] = suivi.gains.get((r["mois"], cle), 0.0) + gain
    for dico in (suivi.capital, suivi.verse, suivi.retire):
        for cle in dico:
            dico[cle] = round(dico[cle], 2)
    return suivi


def depenses_par_categorie(conn: sqlite3.Connection, mois: str) -> dict[str, dict]:
    """{categorie: {realise, nb}} pour un mois. realise > 0 = sortie d'argent."""
    rows = conn.execute(
        "SELECT categorie, -SUM(montant) AS realise, COUNT(*) AS nb "
        "FROM comptees WHERE mois = ? GROUP BY categorie", (mois,)).fetchall()
    return {r["categorie"]: {"realise": float(r["realise"] or 0.0), "nb": int(r["nb"])}
            for r in rows}


def charges_fixes(conn: sqlite3.Connection, mois: str) -> set[tuple[str, str]]:
    """Commercants qui se comportent comme une CHARGE FIXE mensuelle.

    Critere : present dans au moins 2 des 3 mois precedents, et jamais plus
    d'une fois par mois. Loyer, abonnement, assurance, forfait -> oui.
    Supermarche -> non : il revient tous les mois, mais plusieurs fois par mois,
    donc sa depense continue de courir et doit etre extrapolee.

    C'est la frequence qui separe les deux, pas la simple recurrence : sans ce
    filtre, les courses seraient gelees au montant deja depense et la projection
    sous-estimerait systematiquement.
    """
    precedents = [_mois_precedent(mois, k) for k in (1, 2, 3)]
    marques = ",".join("?" * len(precedents))
    rows = conn.execute(
        f"SELECT categorie, signature, mois, COUNT(*) AS n FROM comptees "
        f"WHERE mois IN ({marques}) AND signature <> '' "
        f"GROUP BY categorie, signature, mois", precedents).fetchall()

    par_commercant: dict[tuple[str, str], list[int]] = {}
    for r in rows:
        par_commercant.setdefault((r["categorie"], r["signature"]), []).append(int(r["n"]))

    return {cle for cle, comptes in par_commercant.items()
            if len(comptes) >= 2 and max(comptes) <= 1}


def detail_recurrence(conn: sqlite3.Connection, mois: str) -> dict[str, dict]:
    """Separe, par categorie, le realise en charges FIXES et depenses VARIABLES.

    Cette distinction n'existe que pour la projection de fin de mois. Extrapoler
    un loyer au prorata des jours ecoules est absurde : au 10 du mois, un loyer
    deja preleve serait compte trois fois. Les charges fixes sont donc prises
    telles quelles, seul le variable est extrapole.
    """
    fixes = charges_fixes(conn, mois)

    detail: dict[str, dict] = {}
    rows = conn.execute(
        "SELECT categorie, signature, COUNT(*) AS n, -SUM(montant) AS realise "
        "FROM comptees WHERE mois = ? GROUP BY categorie, signature",
        (mois,)).fetchall()
    for r in rows:
        entree = detail.setdefault(r["categorie"],
                                   {"recurrent": 0.0, "variable": 0.0})
        # Un commercant habituellement mensuel mais vu plusieurs fois ce mois-ci
        # n'agit plus comme une charge fixe : on le remet dans le variable.
        est_fixe = ((r["categorie"], r["signature"]) in fixes and int(r["n"]) <= 1)
        entree["recurrent" if est_fixe else "variable"] += float(r["realise"] or 0.0)
    return detail


def _statut(ratio: float | None, config: Config, est_objectif: bool = False) -> str:
    """Statut d'une ligne de budget.

    Cas normal (depense) : le budget est un PLAFOND, on alerte en le depassant.
    Cas epargne          : le budget est un OBJECTIF, on alerte en restant
                           en dessous. Atteindre 100 % de sa cible d'epargne
                           est le resultat recherche, pas un incident.
    """
    if ratio is None:
        return STATUT_HORS_BUDGET

    if est_objectif:
        if ratio >= config.seuil_alerte:
            return STATUT_OK              # objectif atteint
        if ratio >= config.seuil_warning:
            return STATUT_WARNING         # presque, mais pas tout a fait
        return STATUT_ALERTE              # objectif d'epargne non tenu

    if ratio >= config.seuil_alerte:
        return STATUT_ALERTE
    if ratio >= config.seuil_warning:
        return STATUT_WARNING
    return STATUT_OK


def analyser_mois(conn: sqlite3.Connection, config: Config,
                  mois: str) -> SyntheseMois:
    """Construit la synthese complete d'un mois : realise, budgets, alertes."""
    agregats = depenses_par_categorie(conn, mois)
    mois_analyses = [mois]

    synthese = SyntheseMois(mois=mois, libelle=libelle_mois(mois))
    synthese.est_mois_en_cours = (mois == mois_courant())

    jours_total = calendar.monthrange(int(mois[:4]), int(mois[5:7]))[1]
    synthese.jours_total = jours_total

    if synthese.est_mois_en_cours:
        # Denominateur de la projection = periode reellement COUVERTE par les
        # donnees, pas simplement la date du jour. Un releve peut contenir des
        # operations datees apres aujourd'hui (virements programmes) : les
        # rapporter a 11 jours ecoules gonflerait la projection artificiellement.
        derniere = conn.execute(
            "SELECT MAX(date_op) AS d FROM visibles WHERE mois=?",
            (mois,)).fetchone()["d"]
        jour_couvert = int(derniere[8:10]) if derniere else 0
        synthese.jours_ecoules = min(max(date.today().day, jour_couvert), jours_total)
    else:
        synthese.jours_ecoules = jours_total

    # Recurrent vs variable : necessaire pour une projection honnete
    recurrences = (detail_recurrence(conn, mois)
                   if synthese.est_mois_en_cours else {})

    # Historique pour les tendances
    m1 = depenses_par_categorie(conn, _mois_precedent(mois, 1))
    historique = [depenses_par_categorie(conn, _mois_precedent(mois, k))
                  for k in (1, 2, 3)]

    for categorie in config.categories:
        type_cat = config.type_categorie(categorie)
        donnees = agregats.get(categorie, {"realise": 0.0, "nb": 0})
        realise = donnees["realise"]
        nb = donnees["nb"]

        if type_cat == "revenu":
            # Pour les revenus, realise est negatif (entree d'argent) : on inverse
            synthese.total_revenus += -realise
            if realise > 0.005:
                synthese.revenus_negatifs.append((categorie, round(realise, 2)))
            continue

        if type_cat == "transfert":
            # Argent deplace entre tes comptes : ni depense ni revenu. Aucune
            # ligne de budget, aucun total, aucune part dans les graphiques.
            synthese.nb_virements_internes += nb
            synthese.net_virements_internes += -realise
            continue

        if type_cat == "technique":
            # Non classe : compte quand meme, en attendant d'etre classe. Une
            # depense inconnue reste une depense ; l'ignorer sous-estimerait le
            # mois tant que la validation n'est pas faite.
            synthese.nb_a_classer += nb
            synthese.net_a_classer += -realise
            entrees, sorties = entrees_sorties(conn, mois_analyses, categorie)
            synthese.total_depenses += sorties
            synthese.total_revenus += entrees
            if nb:
                synthese.lignes.append(LigneBudget(
                    categorie=categorie, libelle=config.libelle_categorie(categorie),
                    couleur=config.couleur(categorie), realise=realise,
                    budget=None, ratio=None, statut=STATUT_HORS_BUDGET,
                    reste=None, nb_transactions=nb))
            continue

        if type_cat == "epargne":
            # Versements nets (+) ou retraits nets (-), pour l'objectif. Hors de
            # l'excedent : seul le gain d'un retrait compte (voir suivi_epargne).
            synthese.total_epargne += realise
        else:
            synthese.total_depenses += realise

        # Budget DE CE MOIS : un changement ulterieur ne le reecrit pas.
        budget = config.budget_mensuel(categorie, mois)
        ratio = (realise / budget) if budget else None
        reste = (budget - realise) if budget else None

        est_objectif = (type_cat == "epargne")
        ligne = LigneBudget(
            categorie=categorie,
            libelle=config.libelle_categorie(categorie),
            couleur=config.couleur(categorie),
            realise=round(realise, 2),
            budget=budget,
            ratio=ratio,
            statut=_statut(ratio, config, est_objectif),
            reste=round(reste, 2) if reste is not None else None,
            nb_transactions=nb,
            est_objectif=est_objectif,
        )

        # Projection fin de mois (mois en cours uniquement).
        # Les charges recurrentes sont comptees une fois, seul le variable est
        # extrapole ; et on attend quelques jours pour que l'extrapolation ait
        # un sens (au 2 du mois, x15 ne veut rien dire).
        if (config.projection_activee and synthese.est_mois_en_cours
                and synthese.jours_ecoules >= JOURS_MINI_PROJECTION and budget):
            part = recurrences.get(categorie, {"recurrent": 0.0, "variable": realise})
            projection = (part["recurrent"]
                          + part["variable"] * jours_total / synthese.jours_ecoules)
            ligne.projection = round(projection, 2)
            ligne.ratio_projection = projection / budget
            # Une trajectoire qui depasse le plafond vaut avertissement, meme si
            # le realise du jour est encore sous le seuil. Sans objet pour une
            # ligne d'epargne : y depasser sa cible n'est pas un probleme.
            if (not est_objectif and ligne.statut == STATUT_OK
                    and ligne.ratio_projection >= config.seuil_projection):
                ligne.statut = STATUT_WARNING

        ligne.mois_precedent = round(m1.get(categorie, {}).get("realise", 0.0), 2)
        valeurs = [h.get(categorie, {}).get("realise", 0.0) for h in historique]
        ligne.moyenne_3_mois = round(sum(valeurs) / len(valeurs), 2) if valeurs else None

        if budget:
            synthese.total_budget += budget
        synthese.lignes.append(ligne)

    row = conn.execute(
        "SELECT SUM(exclue = 0) n, SUM(statut='a_valider') attente, "
        "SUM(CASE WHEN exclue = 0 THEN montant ELSE 0 END) flux, SUM(exclue = 1) nc, "
        "SUM(CASE WHEN exclue = 1 THEN montant ELSE 0 END) netnc "
        "FROM visibles WHERE mois=?", (mois,)).fetchone()
    synthese.nb_non_comptees = int(row["nc"] or 0)
    synthese.net_non_comptees = round(float(row["netnc"] or 0.0), 2)
    synthese.nb_transactions = int(row["n"] or 0)
    synthese.nb_a_valider = int(row["attente"] or 0)
    synthese.flux_reel = round(float(row["flux"] or 0.0), 2)
    synthese.gains_epargne = suivi_epargne(conn, config).gains_sur(mois_analyses)
    synthese.total_revenus += synthese.gains_epargne
    synthese.total_depenses = round(synthese.total_depenses, 2)
    synthese.total_revenus = round(synthese.total_revenus, 2)
    synthese.total_epargne = round(synthese.total_epargne, 2)
    synthese.net_a_classer = round(synthese.net_a_classer, 2)
    synthese.net_virements_internes = round(synthese.net_virements_internes, 2)

    return synthese


def historique(conn: sqlite3.Connection, config: Config, mois: str,
               profondeur: int = 6) -> list[dict]:
    """Serie [{mois, nb, total, par_categorie{...}}] du plus ancien au plus recent.

    Les mois SANS AUCUNE transaction sont exclus : les tracer a zero ferait
    croire a une chute des depenses alors qu'il s'agit simplement d'une
    periode que la base ne couvre pas encore.
    """
    serie = []
    for recul in range(profondeur - 1, -1, -1):
        m = _mois_precedent(mois, recul) if recul else mois
        nb = int(conn.execute("SELECT COUNT(*) n FROM visibles WHERE mois=?",
                              (m,)).fetchone()["n"])
        if nb == 0:
            continue
        agregats = depenses_par_categorie(conn, m)
        par_cat = {c: round(agregats.get(c, {}).get("realise", 0.0), 2)
                   for c in config.categories_depense()}
        serie.append({"mois": m, "nb": nb,
                      "total": round(sum(v for v in par_cat.values() if v > 0), 2),
                      "par_categorie": par_cat})
    return serie


def plus_grosses_depenses(conn: sqlite3.Connection, mois: str | Sequence[str],
                          limite: int = 8,
                          exclure: tuple[str, ...] = (CATEGORIE_DEFAUT,)
                          ) -> list[sqlite3.Row]:
    """Plus grosses sorties d'argent reelles (virements internes exclus)."""
    liste = [mois] if isinstance(mois, str) else list(mois)
    if not liste:
        return []
    exclure = tuple(exclure) or (CATEGORIE_DEFAUT,)
    marques_mois = ",".join("?" * len(liste))
    marques = ",".join("?" * len(exclure))
    return conn.execute(
        "SELECT date_op, libelle, -montant AS montant, categorie FROM comptees "
        f"WHERE mois IN ({marques_mois}) AND montant < 0 "
        f"AND categorie NOT IN ({marques}) "
        # Colonne qualifiee : un "ORDER BY montant" nu designerait l'ALIAS
        # -montant ci-dessus (positif) et mettrait les plus PETITES sorties en tete.
        "ORDER BY comptees.montant ASC, date_op DESC LIMIT ?",
        (*liste, *exclure, limite)).fetchall()


# Libelle de chaque statut. Deux vocabulaires : un plafond qu'on depasse,
# un objectif qu'on atteint ou non.
MENTIONS = {
    False: {STATUT_OK: "dans le budget",
            STATUT_WARNING: "seuil atteint",
            STATUT_ALERTE: "DEPASSEMENT",
            STATUT_HORS_BUDGET: "pas de budget"},
    True:  {STATUT_OK: "objectif atteint",
            STATUT_WARNING: "objectif presque atteint",
            STATUT_ALERTE: "OBJECTIF NON TENU",
            STATUT_HORS_BUDGET: "pas d'objectif"},
}


def mention(ligne: LigneBudget) -> str:
    if ligne.est_objectif and ligne.realise_compare < 0:
        # Plus retire que verse : dire ce qui s'est passe, pas un pourcentage negatif.
        return "APPORT NET DE L'ÉPARGNE"
    return MENTIONS[ligne.est_objectif][ligne.statut]


def mention_detaillee(ligne: LigneBudget) -> str:
    """Mention qui explique POURQUOI la ligne est signalee.

    Une categorie a 51 % du budget affichee « seuil atteint » se contredit a la
    lecture : c'est la trajectoire qui alerte, pas le realise. On le dit.
    """
    if (not ligne.est_objectif and ligne.ratio is not None
            and ligne.ratio_projection and ligne.ratio < 1.0 <= ligne.ratio_projection):
        return f"projection {ligne.ratio_projection:.0%} en fin de mois"
    return mention(ligne)


def signe_bancaire(valeur_interne: float | None) -> float | None:
    """Convertit un montant interne en signe de releve bancaire.

    En interne, les calculs de budget comptent une SORTIE en positif (c'est ce
    qu'on compare a un plafond). A l'ecran, tout montant realise suit le releve :
    + = argent entre, - = argent sorti. Les budgets, restes et jauges restent en
    valeur absolue : ce sont des limites, pas des mouvements.
    """
    return None if valeur_interne is None else -valeur_interne


def texte_signe(valeur: float | None, devise: str = "", decimales: int = 2) -> str:
    """« +1 234,00 EUR », « -56,78 EUR », « 0,00 EUR » ou « — »."""
    if valeur is None:
        return "—"
    texte = formater_montant(valeur, devise, decimales)
    return f"+{texte}" if round(valeur, decimales) > 0 else texte


def realise_affiche(ligne: LigneBudget) -> float:
    """Valeur de la colonne « Realise », en signe bancaire, pour toute categorie."""
    return -ligne.realise


def texte_realise(ligne: LigneBudget, devise: str = "", decimales: int = 2) -> str:
    return texte_signe(realise_affiche(ligne), devise, decimales)


def texte_progression(ligne: LigneBudget, devise: str = "", decimales: int = 2) -> str:
    """« 420,00 sur 450,00 » (plafond) ou « placé 120,00 sur 300,00 » (objectif)."""
    budget = formater_montant(ligne.budget, devise, decimales)
    if ligne.est_objectif:
        return (f"placé {formater_montant(max(0.0, ligne.realise_compare), devise, decimales)} "
                f"sur {budget}")
    return f"{formater_montant(ligne.realise_compare, devise, decimales)} sur {budget}"


def texte_budget(ligne: LigneBudget, devise: str = "", decimales: int = 2) -> str:
    """« 450,00 EUR », ou « 100,00 EUR (1/10 mois) » quand le budget ne couvre
    qu'une partie de la periode (cree ou retire en cours de route)."""
    if not ligne.budget:
        return "—"
    texte = formater_montant(ligne.budget, devise, decimales)
    if ligne.couverture:
        texte += f" ({ligne.couverture[0]}/{ligne.couverture[1]} mois)"
    return texte


def formater_alerte(ligne: LigneBudget, devise: str = "EUR") -> str:
    """Une ligne d'alerte lisible en terminal."""
    icone = {STATUT_ALERTE: "[ALERTE ]", STATUT_WARNING: "[WARNING]"}.get(
        ligne.statut, "[  OK   ]")
    base = (f"{icone} {ligne.libelle:<14} "
            f"{formater_montant(max(0.0, ligne.realise_compare) if ligne.est_objectif else ligne.realise_compare):>10} / "
            f"{formater_montant(ligne.budget):>10} {devise} "
            f"({ligne.ratio:>5.0%})  {mention(ligne)}")

    if ligne.reste is not None:
        if ligne.est_objectif:
            base += (f"  il manque {formater_montant(ligne.reste, devise)}"
                     if ligne.reste > 0 else "")
        elif ligne.reste < 0:
            base += f"  depassement de {formater_montant(abs(ligne.reste), devise)}"
        else:
            base += f"  reste {formater_montant(ligne.reste, devise)}"

    if (not ligne.est_objectif and ligne.ratio_projection
            and ligne.ratio_projection >= 1.0):
        base += f"  | projection fin de mois : {ligne.ratio_projection:.0%}"
    return base


# ---------------------------------------------------------------------------
# Periodes : un mois, une annee, ou depuis le debut
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Periode:
    """Ce que l'on analyse, et avec quoi on le compare.

    ``mois`` ne contient que les mois OU TU AS DES DONNEES (sauf pour la vue
    mois, qui garde son mois meme vide). C'est ce nombre qui multiplie les
    budgets mensuels : une annee dont les releves commencent en mars compte
    7 mois de budget en septembre, pas 12 -- sinon elle paraitrait
    artificiellement sous-depensee.
    """

    code: str                                  # "2026-09" | "2026" | "tout"
    nature: str                                # "mois" | "annee" | "tout"
    mois: tuple[str, ...]
    libelle: str
    mois_comparaison: tuple[str, ...] = ()
    libelle_comparaison: str = ""
    libelle_moyenne: str = ""

    @property
    def nb_mois(self) -> int:
        return len(self.mois)


# Chiffres ASCII seulement : str.isdigit() accepte aussi « ² » ou « ٠ », que
# int() refuse ensuite (page 500) ou lit comme un autre mois. Annees 1900-2999.
_CODE_PERIODE = re.compile(r"tout|(?:19[0-9]{2}|2[0-9]{3})(?:-(?:0[1-9]|1[0-2]))?")


def code_periode_valide(code: str) -> bool:
    return bool(_CODE_PERIODE.fullmatch(code or ""))


def mois_avec_donnees(conn: sqlite3.Connection) -> list[str]:
    """Mois presents en base, du plus ancien au plus recent (sans les mois
    impossibles, voir stockage.mois_disponibles)."""
    return [r["mois"] for r in conn.execute(
        "SELECT DISTINCT mois FROM visibles ORDER BY mois").fetchall()
        if MOIS_VALIDE.match(r["mois"])]


def annees_avec_donnees(conn: sqlite3.Connection) -> list[str]:
    """Annees presentes en base, de la plus recente a la plus ancienne."""
    return sorted({m[:4] for m in mois_avec_donnees(conn)}, reverse=True)


def construire_periode(conn: sqlite3.Connection, code: str) -> Periode:
    if not code_periode_valide(code):
        raise ValueError(f"Periode invalide : {code!r} (attendu AAAA-MM, AAAA ou tout)")

    disponibles = mois_avec_donnees(conn)
    presents = set(disponibles)

    if code == "tout":
        libelle = "depuis le début"
        if disponibles:
            libelle += (f" ({libelle_mois(disponibles[0])} → "
                        f"{libelle_mois(disponibles[-1])})")
        return Periode(code, "tout", tuple(disponibles), libelle,
                       libelle_moyenne="Moy. mensuelle")

    if len(code) == 4:
        mois = tuple(m for m in disponibles if m.startswith(code))
        precedente = str(int(code) - 1)
        # Annee sur annee a perimetre egal : memes mois de l'annee precedente.
        comparaison = tuple(f"{precedente}{m[4:]}" for m in mois
                            if f"{precedente}{m[4:]}" in presents)
        return Periode(code, "annee", mois, f"année {code}",
                       mois_comparaison=comparaison,
                       libelle_comparaison=(f"{precedente} (mêmes mois)"
                                            if comparaison else ""),
                       libelle_moyenne="Moy. mensuelle")

    return Periode(code, "mois", (code,), libelle_mois(code),
                   mois_comparaison=(_mois_precedent(code, 1),),
                   libelle_comparaison="Mois −1",
                   libelle_moyenne="Moy. 3 mois")


def depenses_par_categorie_multi(conn: sqlite3.Connection,
                                 liste_mois: Sequence[str]) -> dict[str, dict]:
    """Comme depenses_par_categorie, cumule sur plusieurs mois."""
    liste = list(liste_mois)
    if not liste:
        return {}
    marques = ",".join("?" * len(liste))
    rows = conn.execute(
        "SELECT categorie, -SUM(montant) AS realise, COUNT(*) AS nb "
        f"FROM comptees WHERE mois IN ({marques}) GROUP BY categorie",
        liste).fetchall()
    return {r["categorie"]: {"realise": float(r["realise"] or 0.0), "nb": int(r["nb"])}
            for r in rows}


def analyser_periode(conn: sqlite3.Connection, config: Config,
                     periode: Periode) -> SyntheseMois:
    """Synthese d'une periode quelconque.

    Vue mois : exactement analyser_mois (projection de fin de mois comprise).
    Vue annee / depuis le debut : budgets mensuels x nombre de mois couverts,
    comparaison a perimetre egal, pas de projection.
    """
    if periode.nature == "mois":
        synthese = analyser_mois(conn, config, periode.code)
        synthese.periode = periode
        synthese.libelle = periode.libelle
        synthese.nb_mois = 1
        return synthese

    synthese = SyntheseMois(mois=periode.code, libelle=periode.libelle,
                            nb_mois=periode.nb_mois, periode=periode)
    n = periode.nb_mois
    agregats = depenses_par_categorie_multi(conn, periode.mois)
    mois_analyses = list(periode.mois)
    comparaison = (depenses_par_categorie_multi(conn, periode.mois_comparaison)
                   if periode.mois_comparaison else None)
    # Realise mois par mois : un budget cree (ou retire) en cours de periode se
    # compare aux seuls mois qu'il couvre, sinon faux DEPASSEMENT.
    par_mois: dict[tuple[str, str], float] = {}
    if periode.mois:
        marques_pm = ",".join("?" * len(periode.mois))
        for r in conn.execute(
                "SELECT mois, categorie, -SUM(montant) AS realise FROM comptees "
                f"WHERE mois IN ({marques_pm}) GROUP BY mois, categorie",
                list(periode.mois)).fetchall():
            par_mois[(r["mois"], r["categorie"])] = float(r["realise"] or 0.0)

    for categorie in config.categories:
        type_cat = config.type_categorie(categorie)
        donnees = agregats.get(categorie, {"realise": 0.0, "nb": 0})
        realise, nb = donnees["realise"], donnees["nb"]

        if type_cat == "revenu":
            synthese.total_revenus += -realise
            if realise > 0.005:
                synthese.revenus_negatifs.append((categorie, round(realise, 2)))
            continue
        if type_cat == "transfert":
            synthese.nb_virements_internes += nb
            synthese.net_virements_internes += -realise
            continue
        if type_cat == "technique":
            # Non classe : compte quand meme, en attendant d'etre classe. Une
            # depense inconnue reste une depense ; l'ignorer sous-estimerait le
            # mois tant que la validation n'est pas faite.
            synthese.nb_a_classer += nb
            synthese.net_a_classer += -realise
            entrees, sorties = entrees_sorties(conn, mois_analyses, categorie)
            synthese.total_depenses += sorties
            synthese.total_revenus += entrees
            if nb:
                synthese.lignes.append(LigneBudget(
                    categorie=categorie, libelle=config.libelle_categorie(categorie),
                    couleur=config.couleur(categorie), realise=realise,
                    budget=None, ratio=None, statut=STATUT_HORS_BUDGET,
                    reste=None, nb_transactions=nb))
            continue

        if type_cat == "epargne":
            # Versements nets (+) ou retraits nets (-), pour l'objectif. Hors de
            # l'excedent : seul le gain d'un retrait compte (voir suivi_epargne).
            synthese.total_epargne += realise
        else:
            synthese.total_depenses += realise

        # Somme des budgets de chaque mois couvert, chacun avec le montant
        # en vigueur ce mois-la. Si seuls certains mois ont un budget, on ne
        # compare que la depense de ces mois-la.
        mois_budgetes = [m for m in periode.mois if config.budget_mensuel(categorie, m)]
        budget = (round(sum(config.budget_mensuel(categorie, m) for m in mois_budgetes), 2)
                  if mois_budgetes else None)
        partiel = budget is not None and len(mois_budgetes) < n
        realise_budgete = (round(sum(par_mois.get((m, categorie), 0.0)
                                     for m in mois_budgetes), 2) if partiel else None)
        compare = realise_budgete if partiel else realise
        ratio = (compare / budget) if budget else None
        reste = (budget - compare) if budget else None
        est_objectif = (type_cat == "epargne")

        ligne = LigneBudget(
            categorie=categorie,
            libelle=config.libelle_categorie(categorie),
            couleur=config.couleur(categorie),
            realise=round(realise, 2),
            budget=budget,
            ratio=ratio,
            statut=_statut(ratio, config, est_objectif),
            reste=round(reste, 2) if reste is not None else None,
            nb_transactions=nb,
            est_objectif=est_objectif,
            couverture=(len(mois_budgetes), n) if partiel else None,
            realise_budgete=realise_budgete,
        )
        # Champs reutilises : "mois_precedent" porte la valeur de comparaison
        # de la periode, "moyenne_3_mois" la moyenne mensuelle. Les libelles
        # de colonne viennent de la Periode.
        if comparaison is not None:
            ligne.mois_precedent = round(
                comparaison.get(categorie, {}).get("realise", 0.0), 2)
        ligne.moyenne_3_mois = round(realise / n, 2) if n else None

        if budget:
            synthese.total_budget += budget
        synthese.lignes.append(ligne)

    if periode.mois:
        marques = ",".join("?" * len(periode.mois))
        row = conn.execute(
            "SELECT SUM(exclue = 0) n, SUM(statut='a_valider') attente, "
            "SUM(CASE WHEN exclue = 0 THEN montant ELSE 0 END) flux, SUM(exclue = 1) nc, "
            "SUM(CASE WHEN exclue = 1 THEN montant ELSE 0 END) netnc "
            f"FROM visibles WHERE mois IN ({marques})", list(periode.mois)).fetchone()
        synthese.nb_non_comptees = int(row["nc"] or 0)
        synthese.net_non_comptees = round(float(row["netnc"] or 0.0), 2)
        synthese.nb_transactions = int(row["n"] or 0)
        synthese.nb_a_valider = int(row["attente"] or 0)
        synthese.flux_reel = round(float(row["flux"] or 0.0), 2)

    synthese.gains_epargne = suivi_epargne(conn, config).gains_sur(mois_analyses)
    synthese.total_revenus += synthese.gains_epargne
    synthese.total_depenses = round(synthese.total_depenses, 2)
    synthese.total_revenus = round(synthese.total_revenus, 2)
    synthese.total_epargne = round(synthese.total_epargne, 2)
    synthese.net_a_classer = round(synthese.net_a_classer, 2)
    synthese.net_virements_internes = round(synthese.net_virements_internes, 2)
    return synthese


def _point_serie(conn: sqlite3.Connection, config: Config,
                 liste_mois: Sequence[str], cle: str) -> dict | None:
    liste = list(liste_mois)
    marques = ",".join("?" * len(liste))
    nb = int(conn.execute(f"SELECT COUNT(*) n FROM visibles WHERE mois IN ({marques})",
                          liste).fetchone()["n"]) if liste else 0
    if nb == 0:
        return None
    agregats = depenses_par_categorie_multi(conn, liste)
    par_cat = {c: round(agregats.get(c, {}).get("realise", 0.0), 2)
               for c in config.categories_depense()}
    return {"mois": cle, "nb": nb,
            "total": round(sum(v for v in par_cat.values() if v > 0), 2),
            "par_categorie": par_cat}


def serie_periode(conn: sqlite3.Connection, config: Config, periode: Periode,
                  profondeur_mois: int = 6) -> list[dict]:
    """Serie temporelle adaptee a la periode.

    mois  -> les N derniers mois ;
    annee -> chaque mois couvert de l'annee ;
    tout  -> chaque mois, ou chaque annee si l'historique depasse 24 mois
             (au-dela, une courbe mensuelle devient illisible).
    Les points sans donnees sont absents, jamais traces a zero.
    """
    if periode.nature == "mois":
        return historique(conn, config, periode.code, profondeur_mois)

    if periode.nature == "tout" and len(periode.mois) > 24:
        annees = sorted({m[:4] for m in periode.mois})
        points = [_point_serie(conn, config, [m for m in periode.mois if m.startswith(a)], a)
                  for a in annees]
    else:
        points = [_point_serie(conn, config, [m], m) for m in periode.mois]
    return [p for p in points if p]


# ---------------------------------------------------------------------------
# Evolution mois par mois (graphique interactif) et comparaison de periodes
# ---------------------------------------------------------------------------
MOIS_ABREGES = ["janv", "févr", "mars", "avr", "mai", "juin", "juil",
                "août", "sept", "oct", "nov", "déc"]


MOIS_MAX_GRAPHIQUE = 120     # au-dela, une courbe n'est plus lisible


def mois_entre(debut: str, fin: str, limite: int = 1200) -> list[str]:
    """Tous les mois de debut a fin inclus (AAAA-MM), trous compris.

    Compare des entiers : en chaines, « 10000-01 » < « 9999-12 » et la boucle
    ne s'arretait plus. `limite` borne le resultat quoi qu'il arrive.
    """
    annee, num = int(debut[:4]), int(debut[5:7])
    fin_t = (int(fin[:4]), int(fin[5:7]))
    resultat = []
    while (annee, num) <= fin_t and len(resultat) < limite:
        resultat.append(f"{annee:04d}-{num:02d}")
        annee, num = (annee + 1, 1) if num == 12 else (annee, num + 1)
    return resultat


def evolution_mensuelle(conn: sqlite3.Connection, config: Config,
                        periode: Periode) -> dict:
    """Argent sorti chaque mois, par categorie de depense ou d'epargne.

    Fenetre : l'annee de la periode (vue mois ou annee), tout l'historique
    pour « tout ». Les mois SANS AUCUNE operation valent None : la courbe
    s'interrompt au lieu de plonger a zero. Valeur positive = argent sorti ;
    un remboursement net donne un negatif. Series triees du plus gros total
    au plus petit ; une categorie toujours a zero n'apparait pas.
    """
    disponibles = mois_avec_donnees(conn)
    fenetre = (disponibles if periode.nature == "tout"
               else [m for m in disponibles if m.startswith(periode.code[:4])])
    if not fenetre:
        return {"mois": [], "etiquettes": [], "libelles": [], "series": [], "en_cours": None}
    # Les 120 derniers mois au plus : au-dela, la courbe est illisible et la
    # page inutilement lourde.
    debut_fenetre = fenetre[-MOIS_MAX_GRAPHIQUE] if len(fenetre) > MOIS_MAX_GRAPHIQUE \
        else fenetre[0]
    mois = mois_entre(debut_fenetre, fenetre[-1])[-MOIS_MAX_GRAPHIQUE:]
    presents = set(disponibles)
    lignes = conn.execute(
        "SELECT mois, categorie, -SUM(montant) AS sorti FROM comptees "
        "WHERE mois >= ? AND mois <= ? GROUP BY mois, categorie",
        (mois[0], mois[-1])).fetchall()
    par_mois = {(r["mois"], r["categorie"]): float(r["sorti"] or 0.0) for r in lignes}

    plusieurs_annees = mois[0][:4] != mois[-1][:4]
    series = []
    for categorie in config.categories_depense():
        valeurs = [round(par_mois.get((m, categorie), 0.0), 2) if m in presents else None
                   for m in mois]
        if not any(v for v in valeurs if v):
            continue
        meta = config.categories.get(categorie, {})
        series.append({
            "cle": categorie,
            "type": config.type_categorie(categorie),
            "libelle": config.libelle_categorie(categorie),
            "couleur": meta.get("couleur") or "#8a8781",
            "couleur_sombre": meta.get("couleur_sombre") or meta.get("couleur") or "#8a8781",
            "valeurs": valeurs,
            "total": round(sum(v for v in valeurs if v is not None), 2),
        })
    series.sort(key=lambda s: -s["total"])
    # Mois en cours : sa valeur n'est que partielle, la courbe ne doit pas faire
    # croire a une chute. Jour de la derniere operation, comme dans Comparer.
    en_cours = None
    if mois[-1] == mois_courant() and mois[-1] in presents:
        derniere = conn.execute("SELECT MAX(date_op) d FROM visibles WHERE mois=?",
                                (mois[-1],)).fetchone()["d"]
        if derniere:
            en_cours = {"mois": mois[-1], "jour": int(derniere[8:10])}
    return {
        "mois": mois,
        "etiquettes": [MOIS_ABREGES[int(m[5:7]) - 1] + (f" {m[2:4]}" if plusieurs_annees else "")
                       for m in mois],
        "libelles": [libelle_mois(m) for m in mois],
        "series": series,
        "en_cours": en_cours,
    }


def libelle_periode_courte(code: str) -> str:
    if code == "tout":
        return "Depuis le début"
    if len(code) == 4:
        return f"Année {code}"
    libelle = libelle_mois(code)
    return libelle[:1].upper() + libelle[1:]


def comparer_periodes(conn: sqlite3.Connection, config: Config,
                      code_a: str, code_b: str) -> dict:
    """Deux periodes cote a cote, en signe bancaire (+ entre, - sorti).

    Ecart = B - A : positif quand B laisse plus d'argent sur tes comptes
    (moins depense, ou plus recu). Virements internes exclus, comme partout.
    « epargne » = capital place (-) ou repris (+), hors excedent.
    """
    periodes = {"a": construire_periode(conn, code_a), "b": construire_periode(conn, code_b)}
    memes_mois = None
    if (periodes["a"].nature == periodes["b"].nature == "annee" and code_a != code_b):
        # Deux annees : a perimetre egal, comme la colonne « (memes mois) » de
        # l'accueil. Sinon l'annee en cours (3 mois) affronte une annee pleine.
        communs = sorted({m[5:] for m in periodes["a"].mois}
                         & {m[5:] for m in periodes["b"].mois})
        if communs and (len(communs) < periodes["a"].nb_mois
                        or len(communs) < periodes["b"].nb_mois):
            memes_mois = [MOIS_ABREGES[int(mm) - 1] for mm in communs]
            for nom, code in (("a", code_a), ("b", code_b)):
                periodes[nom] = replace(periodes[nom],
                                        mois=tuple(f"{code}-{mm}" for mm in communs))
    resultats = {}
    for nom, code in (("a", code_a), ("b", code_b)):
        periode = periodes[nom]
        synthese = analyser_periode(conn, config, periode)
        derniere = None
        if periode.nature == "mois" and code == mois_courant():
            derniere = conn.execute("SELECT MAX(date_op) d FROM visibles WHERE mois=?",
                                    (code,)).fetchone()["d"]
        resultats[nom] = {
            "code": code,
            "libelle": libelle_periode_courte(code) + (" (mêmes mois)" if memes_mois else ""),
            "nb_mois": periode.nb_mois,
            "nb_operations": synthese.nb_transactions,
            "en_cours_jusquau": derniere,
            "flux": depenses_par_categorie_multi(conn, periode.mois),
            "totaux": {
                "revenus": round(synthese.total_revenus, 2),
                "depenses": round(-synthese.total_depenses, 2),
                "epargne": round(synthese.apport_epargne, 2),
                "excedent": round(synthese.solde, 2),
            },
        }
    lignes = []
    for categorie in config.categories_selectionnables():
        if config.type_categorie(categorie) == "transfert":
            continue
        fa = resultats["a"]["flux"].get(categorie, {"realise": 0.0, "nb": 0})
        fb = resultats["b"]["flux"].get(categorie, {"realise": 0.0, "nb": 0})
        if not (fa["nb"] or fb["nb"]):
            continue
        a, b = round(-fa["realise"], 2), round(-fb["realise"], 2)
        lignes.append({"cle": categorie, "libelle": config.libelle_categorie(categorie),
                       "type": config.type_categorie(categorie),
                       "a": a, "b": b, "ecart": round(b - a, 2),
                       "nb_a": fa["nb"], "nb_b": fb["nb"]})
    lignes.sort(key=lambda l: -max(abs(l["a"]), abs(l["b"])))
    for nom in ("a", "b"):
        resultats[nom].pop("flux")
    totaux_ecart = {k: round(resultats["b"]["totaux"][k] - resultats["a"]["totaux"][k], 2)
                    for k in resultats["a"]["totaux"]}
    return {"a": resultats["a"], "b": resultats["b"], "lignes": lignes,
            "ecarts": totaux_ecart, "memes_mois": memes_mois}


def periode_precedente_avec_donnees(conn: sqlite3.Connection, code: str) -> str | None:
    """La periode de meme nature la plus recente AVANT `code` qui a des operations."""
    if len(code) == 7:
        avant = [m for m in mois_avec_donnees(conn) if m < code]
    elif len(code) == 4:
        avant = [a for a in annees_avec_donnees(conn) if a < code]
    else:
        return None
    return max(avant) if avant else None
