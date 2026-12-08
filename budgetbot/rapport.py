"""Generation du rapport mensuel : Markdown + HTML autonome avec graphiques.

Trois graphiques, trois roles de couleur strictement separes :

  1. Budget vs realise  -> barres horizontales, couleur = STATUT (ok/alerte).
     La couleur de statut ne sert JAMAIS a identifier une categorie.
  2. Repartition        -> anneau, couleur = IDENTITE de la categorie.
     Chaque part est etiquetee : l'identite ne repose jamais sur la teinte seule.
  3. Tendance 6 mois    -> lignes, memes couleurs d'identite qu'en (2).
     Une categorie garde sa teinte quel que soit son rang.

Le HTML embarque les images en base64 : un seul fichier, consultable hors ligne,
rien a telecharger. Il contient aussi un tableau de donnees complet, qui est le
recours d'accessibilite pour les couleurs a faible contraste et pour l'absence
de survol sur une image statique.
"""

from __future__ import annotations

import base64
import html
import io
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")           # aucun backend graphique : rendu fichier uniquement
import matplotlib.pyplot as plt  # noqa: E402

from . import budget as mod_budget                                   # noqa: E402
from .budget import (STATUT_ALERTE, STATUT_HORS_BUDGET, STATUT_OK,   # noqa: E402
                     STATUT_WARNING, SyntheseMois)
from .configuration import Config, dossier_rapports                  # noqa: E402
from . import stockage                                               # noqa: E402
from .normalisation import signature                                 # noqa: E402

plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans", "sans-serif"]

MOIS_FR = mod_budget.MOIS_FR

# Abreviations DISTINCTES : tronquer a 3 lettres donnerait "jui" pour juin
# comme pour juillet, et un axe temporel ambigu.
MOIS_COURT = ["janv", "févr", "mars", "avr", "mai", "juin", "juil",
              "août", "sept", "oct", "nov", "déc"]


@dataclass(frozen=True)
class Theme:
    """Chrome du graphique. Le mode sombre est choisi, pas inverse mecaniquement."""

    nom: str
    surface: str
    ink: str
    ink_secondaire: str
    muted: str
    grille: str
    baseline: str
    piste: str          # fond de la jauge de budget
    cle_couleur: str    # quelle cle de config.yaml lire pour l'identite


CLAIR = Theme("clair", "#fcfcfb", "#0b0b0b", "#52514e", "#898781",
              "#e1e0d9", "#c3c2b7", "#ececE6", "couleur")
SOMBRE = Theme("sombre", "#1a1a19", "#ffffff", "#c3c2b7", "#898781",
               "#2c2c2a", "#383835", "#262624", "couleur_sombre")

# Palette de STATUT, reservee : jamais utilisee comme couleur de serie.
# Sur fond clair, "warning" passe sous 3:1 -> chaque barre porte son libelle.
COULEURS_STATUT = {
    STATUT_OK:          "#0ca30c",
    STATUT_WARNING:     "#fab219",
    STATUT_ALERTE:      "#d03b3b",
    STATUT_HORS_BUDGET: "#898781",
}


def couleur_statut(statut: str) -> str:
    return COULEURS_STATUT.get(statut, "#898781")


def _ecart(ligne, devise: str) -> str:
    """Formulation de l'ecart au budget, selon plafond ou objectif."""
    if ligne.reste is None:
        return ""
    if ligne.est_objectif:
        return (f"il manque {_fmt(ligne.reste, devise)}" if ligne.reste > 0
                else f"objectif depasse de {_fmt(abs(ligne.reste), devise)}")
    if ligne.reste < 0:
        return f"depassement de {_fmt(abs(ligne.reste), devise)}"
    return f"reste {_fmt(ligne.reste, devise)}"


def libelle_mois(mois: str) -> str:
    return mod_budget.libelle_mois(mois)


def libelle_periode(code: str) -> str:
    """Libelle court pour un code de periode : 'septembre 2026', 'année 2026'..."""
    if code == "tout":
        return "depuis le début"
    if len(code) == 4:
        return f"année {code}"
    return libelle_mois(code)


def _libelle_point(cle: str) -> str:
    """Un point de serie est un mois (AAAA-MM) ou une annee entiere (AAAA)."""
    return cle if len(cle) == 4 else libelle_mois(cle)


def couleur_categorie(config: Config, categorie: str, theme: Theme) -> str:
    meta = config.categories.get(categorie, {})
    return meta.get(theme.cle_couleur) or meta.get("couleur") or theme.muted


def _figure_en_png(fig) -> bytes:
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=110, bbox_inches="tight",
                facecolor=fig.get_facecolor())
    plt.close(fig)
    return tampon.getvalue()


def _habiller(ax, theme: Theme) -> None:
    """Chrome recessif : pas de cadre, grille en filet, axes discrets."""
    ax.set_facecolor(theme.surface)
    for cote in ("top", "right", "left"):
        ax.spines[cote].set_visible(False)
    ax.spines["bottom"].set_color(theme.baseline)
    ax.spines["bottom"].set_linewidth(1)
    ax.tick_params(colors=theme.muted, labelsize=9, length=0)
    for etiquette in ax.get_xticklabels() + ax.get_yticklabels():
        etiquette.set_color(theme.ink_secondaire)


# ---------------------------------------------------------------------------
# 1. Budget vs realise
# ---------------------------------------------------------------------------
def graphe_budget(synthese: SyntheseMois, config: Config, theme: Theme) -> bytes | None:
    """Jauges de consommation du budget, une par categorie.

    L'axe est le RATIO au budget, pas l'euro : la question posee est
    « laquelle derive ? », et une categorie a petit budget doit pouvoir
    crier aussi fort qu'une grosse. La repartition en euros est le sujet
    de l'anneau, pas de ce graphique.
    """
    lignes = [l for l in synthese.lignes_triees() if l.budget]
    if not lignes:
        return None

    # Les plus a risque en haut : c'est l'ordre dans lequel on agit.
    lignes = sorted(lignes, key=lambda l: -(l.ratio or 0))

    hauteur = max(2.8, 0.58 * len(lignes) + 1.4)
    fig, ax = plt.subplots(figsize=(9.6, hauteur), facecolor=theme.surface)
    _habiller(ax, theme)

    ratio_max = max(max(l.ratio or 0 for l in lignes), 1.0)
    x_texte = ratio_max * 1.05
    # ~45 % de la largeur reservee a la colonne de texte a droite
    ax.set_xlim(0, x_texte / 0.55)

    positions = range(len(lignes))
    for y, ligne in zip(positions, lignes):
        couleur = couleur_statut(ligne.statut)

        # Piste = 100 % du budget de CETTE categorie ; barre = ce qui est consomme.
        ax.barh(y, 1.0, height=0.58, color=theme.piste, edgecolor="none", zorder=1)
        # Un retrait net d'epargne donne un ratio negatif : pas de barre vers la gauche.
        ax.barh(y, max(0.0, ligne.ratio), height=0.34, color=couleur,
                edgecolor=theme.surface, linewidth=2, zorder=3)

        if ligne.est_objectif:
            texte = (f"placé {mod_budget.formater_montant(max(0.0, ligne.realise_compare), decimales=0)}"
                     f" / {mod_budget.formater_montant(ligne.budget, config.devise, 0)}"
                     f"   {ligne.ratio:.0%}")
        else:
            texte = (f"{mod_budget.formater_montant(ligne.realise_compare, decimales=0)} / "
                     f"{mod_budget.formater_montant(ligne.budget, config.devise, 0)}"
                     f"   {ligne.ratio:.0%}")
        if ligne.statut != STATUT_OK or ligne.est_objectif:
            texte += f"   {mod_budget.mention(ligne)}"
        ax.text(x_texte, y, texte, va="center", ha="left", fontsize=9,
                color=theme.ink_secondaire, zorder=5)

    # Reperes de lecture : le seuil d'avertissement et la limite du budget.
    ax.axvline(config.seuil_warning, color=theme.grille, linewidth=1, zorder=2)
    ax.axvline(1.0, color=theme.baseline, linewidth=1.5, zorder=2)

    ax.set_yticks(list(positions))
    ax.set_yticklabels([l.libelle for l in lignes], fontsize=10)
    ax.set_ylim(len(lignes) - 0.5, -0.8)          # inverse + marge haute
    ax.set_xticks([0, config.seuil_warning, 1.0])
    ax.set_xticklabels(["0", f"{config.seuil_warning:.0%}", "budget"], fontsize=8)
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="x", colors=theme.muted)

    ax.set_title(f"Consommation du budget — {synthese.libelle}",
                 fontsize=12, color=theme.ink, loc="left", pad=16)
    fig.text(0.01, -0.01,
             "Chaque piste = 100 % du budget de la catégorie"
             + (f" (somme des budgets des {synthese.nb_mois} mois couverts)"
                if synthese.nb_mois > 1 else "")
             + " · la couleur est reprise en toutes lettres à droite · pour "
               "l'épargne, le budget est un objectif à atteindre.",
             fontsize=8, color=theme.muted)
    return _figure_en_png(fig)


# ---------------------------------------------------------------------------
# 2. Repartition (anneau)
# ---------------------------------------------------------------------------
def graphe_repartition(synthese: SyntheseMois, config: Config,
                       theme: Theme) -> bytes | None:
    parts = [l for l in synthese.lignes_triees() if l.realise > 0]
    if not parts:
        return None

    total = sum(l.realise for l in parts)
    if total <= 0:
        return None

    fig, ax = plt.subplots(figsize=(7.4, 5.4), facecolor=theme.surface)
    ax.set_facecolor(theme.surface)

    valeurs = [l.realise for l in parts]
    couleurs = [couleur_categorie(config, l.categorie, theme) for l in parts]

    tranches, _ = ax.pie(
        valeurs, colors=couleurs, startangle=90, counterclock=False,
        # 2 px de fond entre deux parts : la separation ne depend pas de la teinte
        wedgeprops=dict(width=0.44, edgecolor=theme.surface, linewidth=2))

    # Etiquetage direct des parts principales seulement : au-dela, les
    # etiquettes se chevauchent. Les petites parts sont portees par la legende,
    # qui liste TOUTES les categories -- aucune identite ne repose sur la
    # couleur seule, y compris pour une part de 2 %.
    for tranche, ligne in zip(tranches, parts):
        fraction = ligne.realise / total
        if fraction < 0.06:
            continue
        angle = (tranche.theta2 + tranche.theta1) / 2
        rad = math.radians(angle)
        x, y = math.cos(rad), math.sin(rad)
        ax.annotate(
            f"{ligne.libelle}\n{fraction:.0%}",
            xy=(x * 0.78, y * 0.78), xytext=(x * 1.16, y * 1.16),
            ha="left" if x >= 0 else "right", va="center",
            fontsize=9, color=theme.ink_secondaire,
            arrowprops=dict(arrowstyle="-", color=theme.grille, linewidth=1))

    ax.text(0, 0.08, mod_budget.formater_montant(total, decimales=0),
            ha="center", va="center", fontsize=21, color=theme.ink)
    ax.text(0, -0.16, f"{config.devise} dépensés", ha="center", va="center",
            fontsize=9, color=theme.muted)

    legende = ax.legend(
        tranches,
        [f"{l.libelle} — "
         f"{mod_budget.formater_montant(l.realise, config.devise, 0)}"
         for l in parts],
        frameon=False, fontsize=8.5, loc="upper center",
        bbox_to_anchor=(0.5, -0.02), ncols=3, handlelength=0.9,
        handleheight=0.9, columnspacing=1.4)
    for texte in legende.get_texts():
        texte.set_color(theme.ink_secondaire)

    ax.set_title(f"Répartition des dépenses — {synthese.libelle}",
                 fontsize=12, color=theme.ink, loc="left", pad=10)
    ax.set_xlim(-1.55, 1.55)
    ax.set_ylim(-1.35, 1.35)
    return _figure_en_png(fig)


# ---------------------------------------------------------------------------
# 3. Tendance
# ---------------------------------------------------------------------------
def graphe_tendance(serie: list[dict], config: Config, theme: Theme) -> bytes | None:
    if len(serie) < 2:
        return None

    cats_depense = [c for c in config.categories
                    if config.type_categorie(c) == "depense"]
    totaux = [round(sum(max(0.0, p["par_categorie"].get(c, 0.0))
                        for c in cats_depense), 2) for p in serie]
    if not any(totaux):
        return None

    # Top 3 categories sur la periode : au plus 4 series tracees, donc
    # legende ET etiquetage direct en fin de ligne.
    cumuls = {c: sum(max(0.0, p["par_categorie"].get(c, 0.0)) for p in serie)
              for c in cats_depense}
    top = sorted(cumuls, key=cumuls.get, reverse=True)[:3]
    top = [c for c in top if cumuls[c] > 0]

    # L'annee n'apparait qu'au premier point et a chaque changement d'annee.
    etiquettes, annee_courante = [], None
    for point in serie:
        if len(point["mois"]) == 4:                     # point annuel
            etiquettes.append(point["mois"])
            continue
        annee, index = point["mois"][:4], int(point["mois"][5:7]) - 1
        if annee != annee_courante:
            etiquettes.append(f"{MOIS_COURT[index]}\n{annee}")
            annee_courante = annee
        else:
            etiquettes.append(MOIS_COURT[index])
    mois = etiquettes
    x = list(range(len(serie)))

    fig, ax = plt.subplots(figsize=(9.2, 4.3), facecolor=theme.surface)
    _habiller(ax, theme)
    ax.grid(axis="y", color=theme.grille, linewidth=1)
    ax.set_axisbelow(True)

    ax.plot(x, totaux, color=theme.ink_secondaire, linewidth=2,
            marker="o", markersize=6, markeredgecolor=theme.surface,
            markeredgewidth=2, label="Total dépenses", zorder=5)

    for categorie in top:
        valeurs = [max(0.0, p["par_categorie"].get(categorie, 0.0)) for p in serie]
        ax.plot(x, valeurs, color=couleur_categorie(config, categorie, theme),
                linewidth=2, marker="o", markersize=6,
                markeredgecolor=theme.surface, markeredgewidth=2,
                label=config.libelle_categorie(categorie), zorder=4)

    # Etiquette directe en bout de ligne, en encre de texte (jamais en couleur
    # de serie) : le point colore a cote porte l'identite.
    marge = max(totaux) * 0.04 if max(totaux) else 1
    ax.text(x[-1] + 0.08, totaux[-1] + marge,
            mod_budget.formater_montant(totaux[-1], decimales=0),
            fontsize=9, color=theme.ink_secondaire, va="bottom")

    ax.set_xticks(x)
    ax.set_xticklabels(mois)
    ax.set_xlim(-0.3, len(serie) - 0.5)
    ax.set_ylabel(config.devise, color=theme.muted, fontsize=9)
    ax.set_title("Évolution des dépenses", fontsize=12, color=theme.ink,
                 loc="left", pad=14)

    legende = ax.legend(frameon=False, fontsize=9, loc="upper left",
                        ncols=4, bbox_to_anchor=(0, -0.12))
    for texte in legende.get_texts():
        texte.set_color(theme.ink_secondaire)
    return _figure_en_png(fig)


# ---------------------------------------------------------------------------
# Assemblage
# ---------------------------------------------------------------------------
def _b64(donnees: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(donnees).decode("ascii")


def _fmt(valeur: float | None, devise: str) -> str:
    return mod_budget.formater_montant(valeur, devise)


def nom_rapport(mois: str, anonymiser: bool, extension: str = "html") -> str:
    """Nom du fichier d'un rapport, distinct selon qu'il est anonymise ou non.

    Un seul nom pour les deux versions ferait se remplacer l'une par l'autre :
    le bilan affiche a l'ecran perdrait ses vrais libelles, ou -- bien pire --
    un telechargement cense etre partageable servirait le cache non masque.
    """
    suffixe = "_anonyme" if anonymiser else ""
    return f"rapport_{mois}{suffixe}.{extension}"


def _lettres(rang: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA : comme les colonnes d'un tableur."""
    texte = ""
    rang += 1
    while rang:
        rang, reste = divmod(rang - 1, 26)
        texte = chr(65 + reste) + texte
    return texte


def pseudonymes(transactions) -> dict[str, str]:
    """Libelle -> « Libellé masqué A », un pseudonyme par commercant.

    Pour un rapport destine a etre transmis, masquer() ne suffit pas : il
    garde les 3 premieres lettres de chaque mot, et un virement a un proche
    (« VIR M. JEAN DUPONT ») livrerait le debut de son nom. Ici, rien n'est
    tire du libelle -- ni prefixe, ni empreinte qu'on pourrait comparer a une
    supposition. Seule la correspondance est gardee : deux lignes du meme
    commercant portent la meme lettre.
    """
    alias: dict[str, str] = {}
    par_commercant: dict[str, str] = {}
    for t in transactions:
        libelle = str(t["libelle"] or "")
        cle = signature(libelle) or libelle.strip().upper()
        if cle not in par_commercant:
            par_commercant[cle] = f"Libellé masqué {_lettres(len(par_commercant))}"
        alias[libelle] = par_commercant[cle]
    return alias


def _libelle_rapport(transaction, alias: dict[str, str] | None) -> str:
    """Libelle a imprimer. En mode anonymise, JAMAIS de repli sur l'original."""
    if alias is None:
        return transaction["libelle"]
    return alias.get(str(transaction["libelle"] or ""), "Libellé masqué")


def construire_markdown(synthese: SyntheseMois, config: Config,
                        serie: list[dict], grosses: list[sqlite3.Row],
                        images: dict[str, str], anonymiser: bool) -> str:
    d = config.devise
    lignes = [
        f"# Rapport budgétaire — {synthese.libelle}",
        "",
        f"*Généré localement le {datetime.now().strftime('%d/%m/%Y à %H:%M')} "
        f"par BudgetBot. Aucune donnée n'a quitté cette machine.*",
        "",
    ]
    if anonymiser:
        lignes += [
            "> **Version anonymisée.** Les libellés des opérations sont remplacés "
            "par « Libellé masqué A, B… » (une lettre par commerçant). Montants, "
            "dates et catégories sont conservés.",
            "",
        ]

    if synthese.nb_a_valider:
        lignes += [
            f"> ⚠️ **{synthese.nb_a_valider} opération(s) de ce mois ne sont pas "
            f"encore validées.** Les chiffres ci-dessous les incluent mais peuvent "
            f"encore changer. Ouvre l'onglet *Validation* de BudgetBot pour les revoir.",
            "",
        ]

    lignes += [
        "## Vue d'ensemble",
        "",
        "| | |",
        "|---|---|",
        f"| Revenus | {mod_budget.texte_signe(synthese.total_revenus, d)} |",
        *([f"| dont gains sur ton épargne (retraits au-delà du capital placé) | "
           f"+{_fmt(synthese.gains_epargne, d)} |"] if synthese.gains_epargne else []),
        f"| Dépenses | {mod_budget.texte_signe(-synthese.total_depenses, d)} |",
        f"| **{'Excédent' if synthese.solde >= 0 else 'Déficit'}** "
        f"(revenus + dépenses) | **{mod_budget.texte_signe(synthese.solde, d)}** |",
        f"| Épargne, hors excédent (− placée, + capital repris) | "
        f"{'+' if synthese.apport_epargne > 0 else ''}{_fmt(synthese.apport_epargne, d)} |",
        f"| Argent réellement entré − sorti | {_fmt(synthese.flux_reel, d)} |",
        *([f"| dont non classé (compté en attendant d'être classé) | "
           f"{_fmt(synthese.net_a_classer, d)} |"]
          if abs(synthese.net_a_classer) >= 0.01 else []),
        *([f"| dont virements internes sans contrepartie (exclus) | "
           f"{_fmt(synthese.net_virements_internes, d)} |"]
          if abs(synthese.net_virements_internes) >= 0.01 else []),
        *([f"| Opérations non comptées (affichées, exclues de tout) | "
           f"{synthese.nb_non_comptees} · {_fmt(synthese.net_non_comptees, d)} |"]
          if synthese.nb_non_comptees else []),
        f"| Budget total alloué | {_fmt(synthese.total_budget, d)} |",
        f"| Opérations comptées | {synthese.nb_transactions} |",
        *([f"| Virements internes | {synthese.nb_virements_internes} "
           f"(exclus des totaux) |"] if synthese.nb_virements_internes else []),
        "",
    ]
    if synthese.taux_epargne is not None and synthese.total_epargne > 0:
        lignes.append(f"Taux d'épargne : **{synthese.taux_epargne:.0%}** des revenus.")
        lignes.append("")
    lignes.append("*L'excédent n'est pas le solde bancaire : BudgetBot ne voit que "
                  "les opérations importées.*")
    lignes.append("")

    # --- alertes ---------------------------------------------------------
    alertes = synthese.alertes()
    lignes += ["## Alertes budgétaires", ""]
    if not alertes:
        lignes += ["Aucune catégorie en dérive ce mois-ci. ✅", ""]
    else:
        lignes += ["| Statut | Catégorie | Réalisé | Budget | % | Écart |",
                   "|---|---|---:|---:|---:|---:|"]
        for l in alertes:
            icone = "🔴" if l.statut == STATUT_ALERTE else "🟠"
            mention = mod_budget.mention(l)
            ecart = _ecart(l, d)
            lignes.append(f"| {icone} {mention} | {l.libelle} | "
                          f"{mod_budget.texte_realise(l, d)} | {mod_budget.texte_budget(l, d)} | "
                          f"{l.ratio:.0%} | {ecart} |")
        lignes.append("")
        for l in alertes:
            if (not l.est_objectif and l.ratio_projection
                    and l.ratio_projection >= 1.0):
                lignes.append(
                    f"- *{l.libelle}* : au rythme actuel, la fin de mois est "
                    f"projetée à **{_fmt(l.projection, d)}** "
                    f"({l.ratio_projection:.0%} du budget).")
        lignes.append("")

    # --- detail ----------------------------------------------------------
    per = synthese.periode
    col_comp = per.libelle_comparaison if per else "Mois −1"
    col_moy = per.libelle_moyenne if per else "Moy. 3 mois"
    if synthese.nb_mois > 1:
        lignes += [f"*Budget de la période = somme des budgets de chacun des "
                   f"{synthese.nb_mois} mois couverts par tes données, chacun avec le "
                   f"montant en vigueur ce mois-là.*", ""]
    entete = ["Catégorie", "Réalisé", "Budget", "%", "Reste"]
    entete += ([col_comp] if col_comp else []) + [col_moy, "Opérations"]
    lignes += ["## Détail par catégorie", "",
               "| " + " | ".join(entete) + " |",
               "|---|" + "---:|" * (len(entete) - 1)]
    for l in synthese.lignes_triees():
        variation = ""
        if l.variation_m1 is not None:
            fleche = "▲" if l.variation_m1 > 0 else "▼"
            variation = f" {fleche} {abs(l.variation_m1):.0%}"
        lignes.append(
            f"| {l.libelle} | {mod_budget.texte_realise(l, d)} | "
            f"{mod_budget.texte_budget(l, d)} | "
            f"{f'{l.ratio:.0%}' if l.ratio is not None else '—'} | "
            f"{_fmt(l.reste, d) if l.reste is not None else '—'} | "
            + (f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.mois_precedent), d)}"
               f"{variation} | " if col_comp else "")
            + f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.moyenne_3_mois), d)} | "
              f"{l.nb_transactions} |")
    lignes.append("")

    # --- graphiques ------------------------------------------------------
    lignes += ["## Graphiques", ""]
    for cle, titre in (("budget", "Budget vs réalisé"),
                       ("repartition", "Répartition des dépenses"),
                       ("tendance", "Évolution des dépenses")):
        if images.get(cle):
            lignes += [f"### {titre}", "", f"![{titre}]({images[cle]})", ""]

    # --- plus grosses depenses -------------------------------------------
    if grosses:
        lignes += ["## Plus grosses dépenses", "",
                   "| Date | Libellé | Montant | Catégorie |", "|---|---|---:|---|"]
        alias = pseudonymes(grosses) if anonymiser else None
        for t in grosses:
            libelle = _libelle_rapport(t, alias)
            lignes.append(
                f"| {t['date_op']} | {libelle} | {_fmt(t['montant'], d)} | "
                f"{config.libelle_categorie(t['categorie'])} |")
        lignes.append("")

    # --- tendance --------------------------------------------------------
    if len(serie) >= 2:
        lignes += ["## Historique", "", "| Période | Total dépenses |", "|---|---:|"]
        cats = [c for c in config.categories if config.type_categorie(c) == "depense"]
        for point in serie:
            total = sum(max(0.0, point["par_categorie"].get(c, 0.0)) for c in cats)
            lignes.append(f"| {_libelle_point(point['mois'])} | {_fmt(total, d)} |")
        lignes.append("")

    return "\n".join(lignes)


def _table_html(synthese: SyntheseMois, config: Config) -> str:
    """Vue tabulaire : le recours d'accessibilite impose par les couleurs."""
    d = config.devise
    per = synthese.periode
    col_comp = per.libelle_comparaison if per else "Mois −1"
    col_moy = per.libelle_moyenne if per else "Moy. 3 mois"
    lignes = ["<table><thead><tr><th>Catégorie</th><th>Réalisé</th><th>Budget</th>"
              "<th>%</th><th>Reste</th>"
              + (f"<th>{html.escape(col_comp)}</th>" if col_comp else "")
              + f"<th>{html.escape(col_moy)}</th>"
              "<th>Opérations</th><th>Statut</th></tr></thead><tbody>"]
    for l in synthese.lignes_triees():
        mention = mod_budget.mention_detaillee(l)
        lignes.append(
            "<tr>"
            f"<td><span class='puce' style='background:{html.escape(config.couleur(l.categorie))}'></span>"
            f"{html.escape(l.libelle)}</td>"
            f"<td class='n'>{mod_budget.texte_realise(l, d)}</td>"
            f"<td class='n'>{html.escape(mod_budget.texte_budget(l, d))}</td>"
            f"<td class='n'>{f'{l.ratio:.0%}' if l.ratio is not None else '—'}</td>"
            f"<td class='n'>{_fmt(l.reste, d) if l.reste is not None else '—'}</td>"
            + (f"<td class='n'>"
               f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.mois_precedent), d)}</td>"
               if col_comp else "")
            + f"<td class='n'>"
              f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.moyenne_3_mois), d)}</td>"
            f"<td class='n'>{l.nb_transactions}</td>"
            f"<td><span class='badge b-{l.statut}'>{html.escape(mention)}</span></td>"
            "</tr>")
    lignes.append("</tbody></table>")
    return "\n".join(lignes)


GABARIT_HTML = """<!doctype html>
<html lang="fr"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BudgetBot — {titre}</title>
<style>
  :root {{
    color-scheme: light dark;
    --surface: #fcfcfb; --plan: #f9f9f7;
    --ink: #0b0b0b; --ink2: #52514e; --muted: #898781;
    --grille: #e1e0d9; --bord: rgba(11,11,11,.10);
    --good:#0ca30c; --warn:#fab219; --crit:#d03b3b;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --surface:#1a1a19; --plan:#0d0d0d;
      --ink:#fff; --ink2:#c3c2b7; --muted:#898781;
      --grille:#2c2c2a; --bord: rgba(255,255,255,.10);
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:28px 20px 64px; background:var(--plan); color:var(--ink);
         font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; }}
  main {{ max-width: 980px; margin: 0 auto; }}
  h1 {{ font-size:23px; margin:0 0 4px; letter-spacing:-.01em; }}
  h2 {{ font-size:15px; margin:34px 0 12px; color:var(--ink);
        text-transform:uppercase; letter-spacing:.06em; }}
  .meta {{ color:var(--muted); font-size:12px; margin-bottom:22px; }}
  .carte {{ background:var(--surface); border:1px solid var(--bord);
            border-radius:10px; padding:18px; margin-bottom:14px; }}
  .tuiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }}
  .tuile {{ background:var(--surface); border:1px solid var(--bord);
            border-radius:10px; padding:14px 16px; }}
  .tuile .k {{ color:var(--muted); font-size:11px; text-transform:uppercase;
               letter-spacing:.06em; }}
  .tuile .v {{ font-size:22px; margin-top:5px; }}
  .banniere {{ border-left:3px solid var(--warn); background:var(--surface);
               border-radius:0 8px 8px 0; padding:12px 16px; margin-bottom:18px;
               color:var(--ink2); font-size:13px; }}
  img {{ max-width:100%; height:auto; display:block; }}
  .sombre {{ display:none; }}
  @media (prefers-color-scheme: dark) {{
    .clair {{ display:none; }} .sombre {{ display:block; }}
  }}
  table {{ border-collapse:collapse; width:100%; font-size:13px;
           font-variant-numeric: tabular-nums; }}
  th {{ text-align:left; color:var(--muted); font-weight:600; font-size:11px;
        text-transform:uppercase; letter-spacing:.05em;
        border-bottom:1px solid var(--grille); padding:8px 10px; }}
  td {{ padding:8px 10px; border-bottom:1px solid var(--grille); color:var(--ink2); }}
  td.n, th.n {{ text-align:right; white-space:nowrap; }}
  tbody tr:last-child td {{ border-bottom:0; }}
  .puce {{ display:inline-block; width:9px; height:9px; border-radius:2px;
           margin-right:8px; vertical-align:middle; }}
  .badge {{ font-size:11px; padding:2px 8px; border-radius:999px;
            border:1px solid var(--bord); white-space:nowrap; }}
  .b-alerte {{ color:var(--crit); border-color:var(--crit); }}
  .b-warning {{ color:var(--ink2); border-color:var(--warn); }}
  .b-ok {{ color:var(--good); border-color:var(--good); }}
  .b-hors_budget {{ color:var(--muted); }}
  details summary {{ cursor:pointer; color:var(--ink2); font-size:13px; }}
  footer {{ margin-top:40px; color:var(--muted); font-size:11px;
            border-top:1px solid var(--grille); padding-top:14px; }}
</style></head>
<body><main>
{corps}
</main></body></html>
"""


def construire_html(synthese: SyntheseMois, config: Config,
                    serie: list[dict], grosses: list[sqlite3.Row],
                    images_clair: dict[str, bytes], images_sombre: dict[str, bytes],
                    anonymiser: bool) -> str:
    d = config.devise
    e = html.escape
    morceaux: list[str] = []

    morceaux.append(f"<h1>Rapport budgétaire — {e(synthese.libelle)}</h1>")
    morceaux.append(
        f"<div class='meta'>Généré localement le "
        f"{datetime.now().strftime('%d/%m/%Y à %H:%M')} · "
        f"{synthese.nb_transactions} opération(s) comptée(s)"
        + (f" dont {synthese.nb_virements_internes} virement(s) interne(s) "
           f"exclu(s) des totaux" if synthese.nb_virements_internes else "")
        + f" · aucune donnée n'a quitté "
        f"cette machine</div>")
    if anonymiser:
        morceaux.append(
            "<div class='banniere'><strong>Version anonymisée.</strong> Les "
            "libellés des opérations sont remplacés par « Libellé masqué A, "
            "B… » (une lettre par commerçant). Montants, dates et catégories "
            "sont conservés.</div>")

    if synthese.nb_a_valider:
        morceaux.append(
            f"<div class='banniere'><strong>{synthese.nb_a_valider} opération(s) "
            f"non validées</strong> sur cette période. Les chiffres les incluent mais ne "
            f"sont pas définitifs — passe par l'onglet <em>Validation</em> de "
            f"BudgetBot pour les revoir.</div>")

    # Tuiles de synthese
    tuiles = [("Revenus", mod_budget.texte_signe(synthese.total_revenus, d)),
              ("Dépenses", mod_budget.texte_signe(-synthese.total_depenses, d)),
              ("Excédent" if synthese.solde >= 0 else "Déficit", _fmt(synthese.solde, d)),
              ("Épargne (hors excédent)", ("+" if synthese.apport_epargne > 0 else "")
               + _fmt(synthese.apport_epargne, d))]
    if synthese.taux_epargne is not None and synthese.total_epargne > 0:
        tuiles.append(("Taux d'épargne", f"{synthese.taux_epargne:.0%}"))
    morceaux.append("<div class='tuiles'>" + "".join(
        f"<div class='tuile'><div class='k'>{e(k)}</div>"
        f"<div class='v'>{e(v)}</div></div>" for k, v in tuiles) + "</div>")
    ecarts = []
    if abs(synthese.apport_epargne) >= 0.01:
        ecarts.append(("épargne placée " if synthese.apport_epargne < 0
                       else "capital d'épargne repris ")
                      + ("+" if synthese.apport_epargne > 0 else "")
                      + _fmt(synthese.apport_epargne, d))
    if abs(synthese.net_virements_internes) >= 0.01:
        ecarts.append(f"virements internes sans contrepartie "
                      f"{_fmt(synthese.net_virements_internes, d)}")
    morceaux.append(
        "<div class='meta' style='margin:10px 0 0'>Montants signés comme sur un "
        f"relevé : + entré, − sorti. Excédent = revenus + dépenses ; l'épargne "
        f"reste à toi, seul son gain compte"
        + (f" (+{e(_fmt(synthese.gains_epargne, d))} sur la période, dans les revenus)"
           if synthese.gains_epargne else "")
        + ". Argent réellement entré − sorti : "
        f"<strong>{e(_fmt(synthese.flux_reel, d))}</strong>"
        + (f" (écart : {e(' · '.join(ecarts))}, hors de l'excédent)" if ecarts else "")
        + ". Ce n'est pas le solde bancaire."
        + (f" Dont {synthese.nb_a_classer} opération(s) à classer "
           f"({e(_fmt(synthese.net_a_classer, d))}), comptée(s) en attendant d'être "
           f"classée(s)." if synthese.nb_a_classer else "")
        + (f" {synthese.nb_non_comptees} opération(s) non comptée(s) "
           f"({e(_fmt(synthese.net_non_comptees, d))}) : exclues de tous les chiffres."
           if synthese.nb_non_comptees else "")
        + "</div>")

    # Alertes
    alertes = synthese.alertes()
    morceaux.append("<h2>Alertes budgétaires</h2>")
    if not alertes:
        morceaux.append("<div class='carte'>Aucune catégorie en dérive sur cette période.</div>")
    if synthese.nb_mois > 1:
        morceaux.append(
            f"<div class='meta' style='margin:4px 0 10px'>Budget de la période = "
            f"somme des budgets de chacun des {synthese.nb_mois} mois couverts par "
            f"tes données.</div>")
    items = []
    for l in alertes:
        mention = mod_budget.mention(l)
        detail = _ecart(l, d)
        projection = ""
        if (not l.est_objectif and l.ratio_projection
                and l.ratio_projection >= 1.0):
            projection = (f" · projection fin de mois "
                          f"{_fmt(l.projection, d)} ({l.ratio_projection:.0%})")
        items.append(
            f"<div class='carte'><span class='badge b-{l.statut}'>{e(mention)}</span> "
            f"<strong> {e(l.libelle)}</strong> — "
            f"{e(mod_budget.texte_progression(l, d))} "
            f"({l.ratio:.0%}) · {detail}{e(projection)}</div>")
    morceaux.extend(items)

    # Graphiques : deux rendus, celui du theme actif s'affiche
    morceaux.append("<h2>Graphiques</h2>")
    for cle, titre in (("budget", "Budget vs réalisé"),
                       ("repartition", "Répartition des dépenses"),
                       ("tendance", "Évolution des dépenses")):
        if not images_clair.get(cle):
            continue
        morceaux.append(
            f"<div class='carte'>"
            f"<img class='clair' src='{_b64(images_clair[cle])}' alt='{e(titre)}'>"
            f"<img class='sombre' src='{_b64(images_sombre[cle])}' alt='{e(titre)}'>"
            f"</div>")

    # Tableau complet (recours d'accessibilite)
    morceaux.append("<h2>Détail par catégorie</h2>")
    morceaux.append("<div class='carte'>" + _table_html(synthese, config) + "</div>")

    if grosses:
        morceaux.append("<h2>Plus grosses dépenses</h2>")
        alias = pseudonymes(grosses) if anonymiser else None
        rangs = "".join(
            "<tr>"
            f"<td>{e(t['date_op'])}</td>"
            f"<td>{e(_libelle_rapport(t, alias))}</td>"
            f"<td class='n'>{_fmt(t['montant'], d)}</td>"
            f"<td>{e(config.libelle_categorie(t['categorie']))}</td></tr>"
            for t in grosses)
        morceaux.append(
            "<div class='carte'><table><thead><tr><th>Date</th><th>Libellé</th>"
            "<th class='n'>Montant</th><th>Catégorie</th></tr></thead>"
            f"<tbody>{rangs}</tbody></table></div>")

    morceaux.append(
        "<footer>BudgetBot · rapport 100 % local, généré hors ligne avec "
        "pandas + matplotlib. Palette catégorielle vérifiée pour les "
        "daltonismes protan / deutan / tritan ; chaque couleur est doublée "
        "d'un libellé.</footer>")

    return GABARIT_HTML.format(titre=e(synthese.libelle),
                               corps="\n".join(morceaux))


def generer(conn: sqlite3.Connection, config: Config, mois: str,
            formats: tuple[str, ...] = ("html", "md"),
            anonymiser: bool | None = None) -> dict[str, Path]:
    """Produit le(s) rapport(s) d'une periode et retourne les chemins ecrits.

    ``mois`` accepte un code de periode : "2026-09", "2026" ou "tout".
    """
    if anonymiser is None:
        anonymiser = bool(config.rapport.get("anonymiser_par_defaut", False))

    periode = mod_budget.construire_periode(conn, mois)
    synthese = mod_budget.analyser_periode(conn, config, periode)
    serie = mod_budget.serie_periode(conn, config, periode,
                                     int(config.rapport.get("mois_historique", 6)))
    grosses = mod_budget.plus_grosses_depenses(
        conn, periode.mois, int(config.rapport.get("top_transactions", 8)),
        exclure=tuple(config.categories_hors_totaux()))

    images: dict[str, dict[str, bytes]] = {"clair": {}, "sombre": {}}
    for nom_theme, theme in (("clair", CLAIR), ("sombre", SOMBRE)):
        for cle, fabrique in (
                ("budget", lambda t=theme: graphe_budget(synthese, config, t)),
                ("repartition", lambda t=theme: graphe_repartition(synthese, config, t)),
                ("tendance", lambda t=theme: graphe_tendance(serie, config, t))):
            donnees = fabrique()
            if donnees:
                images[nom_theme][cle] = donnees

    dossier = dossier_rapports(stockage.chemin_base(conn))
    dossier.mkdir(parents=True, exist_ok=True)
    ecrits: dict[str, Path] = {}

    if "html" in formats:
        chemin = dossier / nom_rapport(mois, anonymiser, "html")
        chemin.write_text(
            construire_html(synthese, config, serie, grosses,
                            images["clair"], images["sombre"], anonymiser),
            encoding="utf-8")
        ecrits["html"] = chemin

    if "md" in formats:
        # Le Markdown reference des PNG sur disque (un .md n'embarque pas d'image)
        fichiers: dict[str, str] = {}
        for cle, donnees in images["clair"].items():
            png = dossier / f"rapport_{mois}_{cle}.png"
            png.write_bytes(donnees)
            fichiers[cle] = png.name
            ecrits[f"png_{cle}"] = png
        chemin = dossier / nom_rapport(mois, anonymiser, "md")
        chemin.write_text(
            construire_markdown(synthese, config, serie, grosses,
                                fichiers, anonymiser), encoding="utf-8")
        ecrits["md"] = chemin

    return ecrits
