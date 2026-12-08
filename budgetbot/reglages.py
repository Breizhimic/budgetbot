"""Modifications de configuration faites depuis l'interface.

Tout est ecrit dans config/personnalisation.yaml, jamais dans config.yaml :
ce dernier est commente a la main et une reecriture automatique detruirait ces
commentaires. personnalisation.yaml est fusionne par-dessus au chargement.

Chaque ecriture est validee en rechargeant la configuration complete. Si le
resultat est invalide, le fichier precedent est restaure : l'interface ne peut
pas laisser BudgetBot dans un etat qui refuse de demarrer.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata

import yaml

from . import configuration
from datetime import date

from .configuration import CATEGORIE_DEFAUT, MOIS_VALIDE, Config, ErreurConfig

TYPES_EDITABLES = ("depense", "epargne", "revenu", "transfert")
LIBELLES_TYPES = {
    "depense": "Dépense (budget = plafond)",
    "epargne": "Épargne (budget = objectif)",
    "revenu": "Revenu (sans budget)",
    "transfert": "Virement interne (hors totaux)",
}

# Palette categorielle validee (daltonisme) puis quelques teintes de repli.
# Au-dela de 8 categories, les couleurs se repetent forcement : l'identite
# repose alors sur les libelles, toujours presents dans les graphiques.
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300",
           "#4a3aa7", "#e34948", "#8a8781", "#5b8fa8", "#b07aa1", "#9c755f"]


class ErreurReglage(ValueError):
    """Saisie refusee : message destine a l'utilisateur."""


# ---------------------------------------------------------------------------
def _lire(config: Config) -> dict:
    chemin = config.chemin_perso
    if not chemin or not chemin.exists():
        return {}
    with open(chemin, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _ecrire(config: Config, donnees: dict) -> None:
    """Ecrit personnalisation.yaml, valide, restaure en cas d'echec."""
    chemin = config.chemin_perso
    precedent = chemin.read_text(encoding="utf-8") if chemin.exists() else None

    entete = ("# Ecrit par l'interface de BudgetBot (onglet Reglages).\n"
              "# Prioritaire sur config.yaml. Modifiable a la main si besoin.\n")
    contenu = entete + yaml.safe_dump(donnees, allow_unicode=True, sort_keys=False)
    chemin.write_text(contenu, encoding="utf-8")

    try:
        configuration.charger(config.chemin_config, config.chemin_regles, chemin)
    except ErreurConfig as exc:
        if precedent is None:
            chemin.unlink(missing_ok=True)
        else:
            chemin.write_text(precedent, encoding="utf-8")
        raise ErreurReglage(f"Modification refusée : {exc}") from exc

    config.recharger_si_modifie(forcer=True)


def _nombre(valeur, champ: str, minimum: float = 0.0,
            maximum: float | None = None) -> float | None:
    texte = str(valeur if valeur is not None else "").strip().replace(",", ".")
    texte = texte.replace(" ", "").replace(" ", "")
    if texte == "":
        return None
    try:
        nombre = float(texte)
    except ValueError:
        raise ErreurReglage(f"{champ} : « {valeur} » n'est pas un nombre.")
    if nombre < minimum or (maximum is not None and nombre > maximum):
        borne = f"entre {minimum:g} et {maximum:g}" if maximum is not None \
            else f"supérieur ou égal à {minimum:g}"
        raise ErreurReglage(f"{champ} : doit être {borne}.")
    return round(nombre, 2)


def _couleur(valeur: str) -> str:
    valeur = (valeur or "").strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", valeur):
        raise ErreurReglage(f"Couleur invalide : « {valeur} » (attendu #rrggbb).")
    return valeur


def cle_depuis_libelle(libelle: str, existantes: set[str]) -> str:
    """'Resto & bars' -> 'resto_bars' ; suffixe numerique si deja pris."""
    texte = unicodedata.normalize("NFKD", libelle)
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()
    base = re.sub(r"[^a-z0-9]+", "_", texte).strip("_")[:30] or "categorie"
    cle, n = base, 2
    while cle in existantes:
        cle, n = f"{base}_{n}", n + 1
    return cle


def couleur_suggeree(config: Config) -> str:
    utilisees = {m.get("couleur", "").lower() for m in config.categories.values()}
    for couleur in PALETTE:
        if couleur not in utilisees:
            return couleur
    return PALETTE[len(config.categories) % len(PALETTE)]


# ---------------------------------------------------------------------------
# Seuils d'alerte
# ---------------------------------------------------------------------------
def modifier_alertes(config: Config, warning_pct, alerte_pct,
                     projection_activee: bool, projection_pct) -> None:
    warning = _nombre(warning_pct, "Seuil d'avertissement", 1, 300)
    alerte = _nombre(alerte_pct, "Seuil d'alerte", 1, 300)
    projection = _nombre(projection_pct, "Seuil de projection", 1, 300)
    if warning is None or alerte is None:
        raise ErreurReglage("Les deux seuils sont obligatoires.")
    if warning > alerte:
        raise ErreurReglage("Le seuil d'avertissement doit être inférieur ou égal "
                            "au seuil d'alerte.")

    donnees = _lire(config)
    alertes = donnees.setdefault("alertes", {})
    alertes["seuil_warning"] = round(warning / 100, 4)
    alertes["seuil_alerte"] = round(alerte / 100, 4)
    alertes["projection_activee"] = bool(projection_activee)
    if projection is not None:
        alertes["seuil_projection"] = round(projection / 100, 4)
    _ecrire(config, donnees)


def modifier_mobile(config: Config, copie_hors_ligne: bool) -> None:
    """Copie hors ligne sur le telephone : activee ou non.

    Desactiver ne peut pas effacer a distance ce qu'un telephone a deja garde :
    c'est le telephone qui l'efface, a sa prochaine visite (en-tete
    X-BudgetBot-Copie: purger, voir web.py).
    """
    donnees = _lire(config)
    donnees.setdefault("mobile", {})["copie_hors_ligne"] = bool(copie_hors_ligne)
    _ecrire(config, donnees)


# ---------------------------------------------------------------------------
# Categories et budgets
# ---------------------------------------------------------------------------
def type_verrouille(config: Config, cle: str) -> bool:
    """« A classer » et la categorie des virements internes ont un role technique :
    changer leur type casserait la detection qui s'appuie dessus."""
    return (cle == CATEGORIE_DEFAUT
            or cle == config.virements_internes.get("categorie")
            or config.type_categorie(cle) not in TYPES_EDITABLES)


def _editable(config: Config, cle: str) -> bool:
    return not type_verrouille(config, cle)


def _dates_dans_config_yaml(config: Config, cle: str) -> bool:
    """config.yaml contient-il lui-meme des changements dates pour cette categorie ?"""
    try:
        with open(config.chemin_config, encoding="utf-8") as f:
            brut = yaml.safe_load(f) or {}
        return bool(((brut.get("budgets_dates") or {}) if isinstance(brut, dict) else {})
                    .get(cle))
    except (OSError, yaml.YAMLError, AttributeError):
        return False


def _oublier_dates(donnees: dict, cle: str, config: Config | None = None) -> None:
    """Efface l'historique date d'une categorie.

    Ceux de config.yaml ne peuvent pas etre retires depuis personnalisation.yaml :
    on y ecrit alors `cle: null`, que la fusion lit comme « ignorer tous les
    changements dates de cette categorie ».
    """
    dates = donnees.get("budgets_dates") or {}
    dates.pop(cle, None)
    if config is not None and _dates_dans_config_yaml(config, cle):
        donnees.setdefault("budgets_dates", {})[cle] = None
    elif not dates:
        donnees.pop("budgets_dates", None)


def annuler_budget_date(config: Config, cle: str, mois: str) -> None:
    """Retire UN changement de budget date (ex. la baisse prevue en janvier 2027).

    Les mois qu'il couvrait reprennent le budget precedent ; rien d'autre ne
    change. C'est la facon d'annuler un changement prevu sans reecrire le passe.
    """
    if cle not in config.categories:
        raise ErreurReglage(f"Catégorie inconnue : {cle}")
    if not MOIS_VALIDE.match(str(mois)):
        raise ErreurReglage(f"Mois invalide : « {mois} ».")
    donnees = _lire(config)
    dates = (donnees.get("budgets_dates") or {}).get(cle) or {}
    cles = {str(k): k for k in dates}
    if mois not in cles:
        if mois in config.budgets_dates.get(cle, {}):
            raise ErreurReglage("Ce changement est écrit dans config.yaml : retire-le "
                                "à la main dans ce fichier.")
        raise ErreurReglage("Ce changement de budget n'existe plus.")
    del dates[cles[mois]]
    if not dates:
        donnees["budgets_dates"].pop(cle, None)
        if not donnees["budgets_dates"]:
            donnees.pop("budgets_dates")
    _ecrire(config, donnees)


def modifier_categories(config: Config, modifications: dict[str, dict],
                        a_partir_de: str | None = None,
                        mois_affiche: str | None = None,
                        budgets_touches: set[str] | None = None) -> int:
    """modifications = {cle: {libelle, type, budget, couleur}} (champs optionnels).

    Budgets :
    - `a_partir_de` = "AAAA-MM" : le nouveau montant vaut a partir de ce mois ;
      les mois anterieurs gardent le leur (baisser 2027 ne touche pas 2026) ;
    - None ou "toujours" : il remplace le budget de TOUS les mois, et l'historique
      de la categorie est efface.
    `budgets_touches` : categories dont l'utilisateur a modifie le champ budget
    (le formulaire le sait : valeur differente de celle affichee, ou champ
    retape). Les autres ne sont jamais modifiees, quel que soit le choix --
    sinon enregistrer un nom effacerait un historique. Sans cette information
    (appel direct), un budget egal a celui de `mois_affiche` est tenu pour non
    touche.
    """
    effet = None if a_partir_de in (None, "", "toujours") else str(a_partir_de)
    if effet is not None and not MOIS_VALIDE.match(effet):
        raise ErreurReglage(f"Mois d'application invalide : « {a_partir_de} ».")
    mois_affiche = mois_affiche or date.today().strftime("%Y-%m")

    donnees = _lire(config)
    categories = donnees.setdefault("categories", {})
    budgets = donnees.setdefault("budgets", {})
    changees = 0

    for cle, champs in modifications.items():
        if cle not in config.categories:
            raise ErreurReglage(f"Catégorie inconnue : {cle}")
        meta_actuelle = config.categories[cle]
        surcharge = categories.setdefault(cle, {})

        if "libelle" in champs:
            libelle = (champs["libelle"] or "").strip()
            if not libelle:
                raise ErreurReglage(f"Le nom de « {cle} » ne peut pas être vide.")
            if libelle != meta_actuelle.get("libelle"):
                surcharge["libelle"] = libelle[:40]
                changees += 1

        if "couleur" in champs and champs["couleur"]:
            couleur = _couleur(champs["couleur"])
            if couleur != (meta_actuelle.get("couleur") or "").lower():
                surcharge["couleur"] = couleur
                surcharge["couleur_sombre"] = couleur
                changees += 1

        if "type" in champs and _editable(config, cle):
            type_cat = champs["type"]
            if type_cat not in TYPES_EDITABLES:
                raise ErreurReglage(f"Type invalide pour « {cle} » : {type_cat}")
            if type_cat != meta_actuelle.get("type"):
                surcharge["type"] = type_cat
                changees += 1

        type_final = surcharge.get("type", meta_actuelle.get("type"))
        if "budget" in champs:
            budget = _nombre(champs["budget"], f"Budget de « {meta_actuelle.get('libelle', cle)} »")
            if type_final not in ("depense", "epargne"):
                # Un revenu ou un virement n'a pas de budget, a aucune date.
                if config.budgets.get(cle) is not None or config.budgets_dates.get(cle):
                    budgets[cle] = None
                    _oublier_dates(donnees, cle, config)
                    changees += 1
            elif budgets_touches is not None and cle not in budgets_touches:
                pass                                   # champ non touche
            elif budgets_touches is None and budget == config.budget_mensuel(cle, mois_affiche):
                pass                                   # appel direct : meme valeur
            elif effet is None:
                if budget != config.budgets.get(cle) or config.budgets_dates.get(cle):
                    budgets[cle] = budget
                    _oublier_dates(donnees, cle, config)
                    changees += 1
            elif budget != config.budget_mensuel(cle, effet):
                donnees.setdefault("budgets_dates", {}).setdefault(cle, {})[effet] = budget
                changees += 1

        if not surcharge:
            categories.pop(cle, None)

    if changees:
        _ecrire(config, donnees)
    return changees


def modifier_capital_epargne(config: Config, valeurs: dict[str, object]) -> int:
    """Capital deja place avant le premier releve, par categorie d'epargne.

    Ecrit meme 0 : un capital pose dans config.yaml doit pouvoir etre remis a
    zero depuis l'interface (personnalisation.yaml surcharge champ par champ).
    """
    donnees = _lire(config)
    categories = donnees.setdefault("categories", {})
    changees = 0
    for cle, valeur in valeurs.items():
        if cle not in config.categories or config.type_categorie(cle) != "epargne":
            raise ErreurReglage(f"Catégorie d'épargne inconnue : {cle}")
        montant = _nombre(valeur, f"Capital de « {config.libelle_categorie(cle)} »") or 0.0
        if round(montant, 2) == round(config.capital_initial(cle), 2):
            continue
        categories.setdefault(cle, {})["capital_initial"] = montant
        changees += 1
    if not categories:
        donnees.pop("categories", None)
    if changees:
        _ecrire(config, donnees)
    return changees


def ajouter_categorie(config: Config, libelle: str, type_cat: str,
                      budget, couleur: str | None = None) -> str:
    libelle = (libelle or "").strip()
    if not libelle:
        raise ErreurReglage("Donne un nom à la catégorie.")
    if type_cat not in TYPES_EDITABLES:
        raise ErreurReglage(f"Type invalide : {type_cat}")
    if any(m.get("libelle", "").strip().lower() == libelle.lower()
           for m in config.categories.values()):
        raise ErreurReglage(f"Une catégorie « {libelle} » existe déjà.")

    cle = cle_depuis_libelle(libelle, set(config.categories))
    couleur = _couleur(couleur) if couleur else couleur_suggeree(config)
    montant = _nombre(budget, "Budget") if type_cat in ("depense", "epargne") else None

    donnees = _lire(config)
    donnees.setdefault("categories", {})[cle] = {
        "libelle": libelle[:40], "couleur": couleur, "couleur_sombre": couleur,
        "type": type_cat}
    if montant is not None:
        donnees.setdefault("budgets", {})[cle] = montant
    _ecrire(config, donnees)
    return cle


def compter_usage(conn: sqlite3.Connection, cle: str) -> tuple[int, int]:
    """(transactions, regles apprises) rattachees a une categorie."""
    tx = conn.execute("SELECT COUNT(*) n FROM transactions WHERE categorie=?",
                      (cle,)).fetchone()["n"]
    regles = conn.execute("SELECT COUNT(*) n FROM regles_apprises WHERE categorie=?",
                          (cle,)).fetchone()["n"]
    return int(tx), int(regles)


def supprimer_categorie(conn: sqlite3.Connection, config: Config, cle: str) -> int:
    """Supprime une categorie creee dans l'interface.

    Ses transactions ne disparaissent pas : elles repassent en « A classer » et
    A VALIDER, pour etre reclassees. Les regles apprises qui y menaient sont
    supprimees (elles pointeraient vers une categorie inexistante).
    Retourne le nombre de transactions a reclasser.
    """
    if cle not in config.categories:
        raise ErreurReglage(f"Catégorie inconnue : {cle}")
    if cle in config.categories_de_base:
        raise ErreurReglage(
            "Cette catégorie fait partie de la configuration de base (config.yaml, "
            "référencée par les règles) : elle ne peut pas être supprimée ici. "
            "Tu peux la renommer ou retirer son budget.")

    libelle = config.libelle_categorie(cle)
    donnees = _lire(config)
    (donnees.get("categories") or {}).pop(cle, None)
    (donnees.get("budgets") or {}).pop(cle, None)
    _oublier_dates(donnees, cle, config)
    _ecrire(config, donnees)

    cur = conn.execute(
        "UPDATE transactions SET categorie=?, statut='a_valider', source='defaut', "
        "confiance=0.0, detail=? WHERE categorie=?",
        (CATEGORIE_DEFAUT, f"catégorie supprimée : {libelle}", cle))
    conn.execute("DELETE FROM regles_apprises WHERE categorie=?", (cle,))
    conn.commit()
    return cur.rowcount
