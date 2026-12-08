"""Chargement et validation de config/config.yaml et config/rules.yaml."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RACINE = Path(__file__).resolve().parent.parent
DOSSIER_CONFIG = RACINE / "config"
DOSSIER_DATA = RACINE / "data"
DOSSIER_IMPORTS = DOSSIER_DATA / "incoming"
DOSSIER_RAPPORTS = DOSSIER_DATA / "reports"
DOSSIER_MODELES = DOSSIER_DATA / "models"
CHEMIN_DB = DOSSIER_DATA / "budgetbot.db"


def dossier_rapports(chemin_db: Path | str | None = None) -> Path:
    """Ou ecrire les rapports de CETTE base.

    La base principale garde data/reports/. Toute autre base (--db, tests)
    ecrit a cote de son propre fichier : sinon un rapport de test ecraserait
    rapport_2026-09.html de la vraie base, et le cache du bilan -- plus recent
    que les transactions -- servirait des chiffres qui ne sont pas les tiens.
    """
    if not chemin_db or str(chemin_db) == ":memory:":
        return DOSSIER_RAPPORTS
    base = Path(chemin_db)
    try:
        if base.resolve() == CHEMIN_DB.resolve():
            return DOSSIER_RAPPORTS
    except OSError:
        pass
    return base.parent / "reports"


def dossier_imports(chemin_db: Path | str | None = None) -> Path:
    """Ou atterrissent les releves deposes pour CETTE base.

    Meme raison que dossier_rapports(), avec un enjeu de confidentialite en
    plus : plusieurs personnes peuvent avoir chacune leur base sur la machine
    (voir profils.py). Un dossier de depot commun ferait apparaitre les noms
    de fichiers de l'une dans l'onglet Importer de l'autre.
    """
    if not chemin_db or str(chemin_db) == ":memory:":
        return DOSSIER_IMPORTS
    base = Path(chemin_db)
    try:
        if base.resolve() == CHEMIN_DB.resolve():
            return DOSSIER_IMPORTS
    except OSError:
        pass
    return base.parent / "incoming"


def chemin_modele(chemin_db: Path | str | None = None) -> Path | None:
    """Ou vit le classifieur entraine sur CETTE base.

    Base principale -> data/models/. Toute autre base (--db, tests) range son
    modele a cote de son propre fichier, pour la meme raison que les rapports :
    rien de ce qu'une base de test produit ne doit atterrir dans les dossiers
    de la vraie. Retourne None pour une base en memoire (rien a persister).
    """
    base = str(chemin_db or CHEMIN_DB)
    if not base or base == ":memory:":
        return None
    chemin = Path(base)
    nom = f"classifieur_{chemin.stem}.joblib"
    try:
        if chemin.resolve() == CHEMIN_DB.resolve():
            return DOSSIER_MODELES / nom
    except OSError:
        pass
    return chemin.parent / "models" / nom

CATEGORIE_DEFAUT = "a_classer"
# Mois au format AAAA-MM, annees 1900 a 2999, chiffres ASCII (\d accepte aussi
# « ٢ » ou « ² »). Cle des budgets dates, et mois qu'une periode sait afficher :
# une operation datee « 31/12/9999 » (importee par une ancienne version) reste
# hors de toutes les periodes au lieu de casser les pages.
MOIS_VALIDE = re.compile(r"^(?:19[0-9]{2}|2[0-9]{3})-(0[1-9]|1[0-2])\Z")
# transfert : argent qui passe d'un de tes comptes a un autre. Ni depense ni
# revenu -- exclu de tous les totaux, budgets et graphiques.
TYPES_CATEGORIE = {"depense", "revenu", "epargne", "technique", "transfert"}


class ErreurConfig(RuntimeError):
    """Configuration invalide : message destine a l'utilisateur."""


@dataclass
class Regle:
    """Une regle de categorisation issue de rules.yaml."""

    nom: str
    categorie: str
    priorite: int = 50
    mots_cles: list[str] = field(default_factory=list)
    regex: list[re.Pattern] = field(default_factory=list)
    sens: str = "tous"          # debit | credit | tous
    min_montant: float | None = None
    max_montant: float | None = None

    def correspond(self, libelle_norm: str, montant: float) -> bool:
        """Vrai si la regle s'applique a cette transaction."""
        if self.sens == "debit" and montant >= 0:
            return False
        if self.sens == "credit" and montant <= 0:
            return False

        absolu = abs(montant)
        if self.min_montant is not None and absolu < self.min_montant:
            return False
        if self.max_montant is not None and absolu > self.max_montant:
            return False

        for mot in self.mots_cles:
            if mot in libelle_norm:
                return True
        for motif in self.regex:
            if motif.search(libelle_norm):
                return True
        return False


@dataclass
class Config:
    brut: dict[str, Any]
    regles: list[Regle]
    chemin_config: Path
    chemin_regles: Path
    chemin_perso: Path | None = None
    # Categories definies dans config.yaml : les seules que l'interface ne
    # permet pas de supprimer (rules.yaml peut y faire reference).
    categories_de_base: frozenset[str] = frozenset()
    empreinte: tuple = ()
    erreur_rechargement: str | None = None

    # -- rechargement a chaud ----------------------------------------------
    def _empreinte_fichiers(self) -> tuple:
        signature = []
        for chemin in (self.chemin_config, self.chemin_regles, self.chemin_perso):
            try:
                etat = chemin.stat() if chemin else None
                signature.append((etat.st_mtime_ns, etat.st_size) if etat else None)
            except (FileNotFoundError, OSError):
                signature.append(None)
        return tuple(signature)

    def recharger_si_modifie(self, forcer: bool = False) -> bool:
        """Relit les fichiers s'ils ont change, en place.

        Le serveur web garde le meme objet Config pour toute sa duree de vie :
        sans ce rechargement, un budget modifie dans config.yaml ne serait pris
        en compte qu'au redemarrage. Mise a jour EN PLACE, pour que toutes les
        references existantes voient la nouvelle configuration.

        Si le nouveau contenu est invalide, l'ancienne configuration reste
        active et l'erreur est conservee pour etre affichee.
        """
        actuelle = self._empreinte_fichiers()
        if not forcer and actuelle == self.empreinte:
            return False
        try:
            neuve = charger(self.chemin_config, self.chemin_regles, self.chemin_perso)
        except ErreurConfig as exc:
            self.erreur_rechargement = str(exc)
            self.empreinte = actuelle          # ne pas reessayer en boucle
            return False
        for nom in ("brut", "regles", "categories_de_base", "empreinte"):
            setattr(self, nom, getattr(neuve, nom))
        self.erreur_rechargement = None
        return True

    # -- acces confort -----------------------------------------------------
    @property
    def categories(self) -> dict[str, dict]:
        return self.brut["categories"]

    @property
    def budgets(self) -> dict[str, float]:
        """Budgets mensuels DE BASE : ceux des mois anterieurs a tout changement date."""
        return {k: float(v) for k, v in (self.brut.get("budgets") or {}).items()
                if v is not None}

    @property
    def budgets_dates(self) -> dict[str, dict[str, float | None]]:
        """Changements de budget dates : {categorie: {"AAAA-MM": montant ou None}}.

        Un changement vaut a partir de son mois, jusqu'au changement suivant ;
        les mois anterieurs au premier gardent le budget de base. C'est ce qui
        permet de passer les voyages de 200 a 100 en 2027 sans reecrire 2026.
        None = plus de budget a partir de ce mois.
        """
        resultat = {}
        for categorie, dates in (self.brut.get("budgets_dates") or {}).items():
            if not dates:
                continue
            resultat[categorie] = {
                str(mois): (None if montant is None else float(montant))
                for mois, montant in sorted(dates.items(), key=lambda kv: str(kv[0]))}
        return resultat

    def budget_mensuel(self, categorie: str, mois: str) -> float | None:
        """Budget de la categorie pour UN mois donne (AAAA-MM). 0 ou absent : None."""
        valeur = self.budgets.get(categorie)
        for depuis, montant in self.budgets_dates.get(categorie, {}).items():
            if depuis > mois:
                break
            valeur = montant
        return float(valeur) if valeur else None

    def budget_periode(self, categorie: str, liste_mois) -> float | None:
        """Somme des budgets de chacun des mois : une annee a cheval sur un
        changement additionne les deux montants, chacun sur ses mois."""
        valeurs = [self.budget_mensuel(categorie, m) for m in liste_mois]
        valeurs = [v for v in valeurs if v]
        return round(sum(valeurs), 2) if valeurs else None

    def historique_budget(self, categorie: str) -> list[tuple[str | None, float | None]]:
        """[(None, base), ("2027-01", 100.0), ...] -- pour l'affichage."""
        if not self.budgets_dates.get(categorie):
            return []
        return [(None, self.budgets.get(categorie))] + list(
            self.budgets_dates[categorie].items())

    @property
    def devise(self) -> str:
        return self.brut.get("general", {}).get("devise", "EUR")

    @property
    def compte_par_defaut(self) -> str:
        return self.brut.get("general", {}).get("compte_par_defaut", "compte_courant")

    @property
    def seuil_warning(self) -> float:
        return float(self.brut.get("alertes", {}).get("seuil_warning", 0.80))

    @property
    def seuil_alerte(self) -> float:
        return float(self.brut.get("alertes", {}).get("seuil_alerte", 1.00))

    @property
    def projection_activee(self) -> bool:
        return bool(self.brut.get("alertes", {}).get("projection_activee", True))

    @property
    def seuil_projection(self) -> float:
        return float(self.brut.get("alertes", {}).get("seuil_projection", 1.00))

    @property
    def seuil_revue_manuelle(self) -> float:
        return float(self.brut.get("categorisation", {}).get("seuil_revue_manuelle", 0.75))

    @property
    def ml(self) -> dict:
        base = {"actif": True, "min_exemples": 40, "min_categories": 3,
                "seuil_confiance": 0.65}
        base.update(self.brut.get("categorisation", {}).get("ml_fallback", {}) or {})
        return base

    @property
    def acces_distant(self) -> dict:
        base = {"actif": False, "port": 8766, "utilisateurs_autorises": []}
        base.update(self.brut.get("acces_distant") or {})
        return base

    @property
    def virements_internes(self) -> dict:
        base = {"actif": True, "categorie": "virement_interne",
                "fenetre_jours": 4, "montant_min": 10}
        base.update(self.brut.get("categorisation", {})
                    .get("virements_internes", {}) or {})
        return base

    def categories_hors_totaux(self) -> list[str]:
        """Categories qui ne sont ni une depense ni un revenu : les virements entre
        tes comptes. Le non classe, lui, compte en attendant d'etre classe."""
        return [c for c, m in self.categories.items() if m.get("type") == "transfert"]

    @property
    def csv_mapping(self) -> dict:
        return self.brut.get("csv_mapping") or {}

    @property
    def rapport(self) -> dict:
        base = {"mois_historique": 6, "top_transactions": 8,
                "anonymiser_par_defaut": False}
        base.update(self.brut.get("rapport") or {})
        return base

    @property
    def mobile(self) -> dict:
        base = {"copie_hors_ligne": False}
        base.update(self.brut.get("mobile") or {})
        return base

    @property
    def copie_hors_ligne(self) -> bool:
        """Le telephone peut-il garder une copie des pages de consultation ?"""
        return self.mobile.get("copie_hors_ligne") is True

    @property
    def web(self) -> dict:
        base = {"host": "127.0.0.1", "port": 8765, "ouvrir_navigateur": True}
        base.update(self.brut.get("web") or {})
        return base

    # -- helpers categories ------------------------------------------------
    def libelle_categorie(self, cle: str) -> str:
        return self.categories.get(cle, {}).get("libelle", cle)

    def couleur(self, cle: str) -> str:
        return self.categories.get(cle, {}).get("couleur", "#888888")

    def type_categorie(self, cle: str) -> str:
        return self.categories.get(cle, {}).get("type", "depense")

    def capital_initial(self, cle: str) -> float:
        """Capital deja place sur une categorie d'epargne AVANT le premier releve
        importe. Sans lui, retirer de l'argent place avant les releves passerait
        pour un gain."""
        try:
            return max(0.0, float(self.categories.get(cle, {}).get("capital_initial") or 0.0))
        except (TypeError, ValueError):
            return 0.0

    def categories_depense(self) -> list[str]:
        """Categories comptant comme une sortie d'argent (depense + epargne)."""
        return [c for c, m in self.categories.items()
                if m.get("type") in ("depense", "epargne")]

    def categories_budgetees(self, mois: str | None = None) -> dict[str, float]:
        """Categories avec un budget strictement positif pour ce mois (defaut : le mois en cours)."""
        from datetime import date as _date
        mois = mois or _date.today().strftime("%Y-%m")
        return {c: b for c in self.categories
                if (b := self.budget_mensuel(c, mois))}

    def categories_selectionnables(self) -> list[str]:
        """Ordre d'affichage dans l'interface de validation."""
        ordre = {"depense": 0, "epargne": 1, "revenu": 2, "transfert": 3,
                 "technique": 4}
        return sorted(self.categories,
                      key=lambda c: (ordre.get(self.type_categorie(c), 9),
                                     self.libelle_categorie(c)))


def _compiler_regles(donnees: dict, categories: set[str], chemin: Path) -> list[Regle]:
    regles: list[Regle] = []
    brutes = donnees.get("regles") or []
    if not isinstance(brutes, list):
        raise ErreurConfig(f"{chemin} : la cle 'regles' doit etre une liste.")

    for i, r in enumerate(brutes, 1):
        nom = r.get("nom", f"regle_{i}")
        categorie = r.get("categorie")
        if not categorie:
            raise ErreurConfig(f"{chemin} : regle '{nom}' sans categorie.")
        if categorie not in categories:
            raise ErreurConfig(
                f"{chemin} : regle '{nom}' vise la categorie '{categorie}' "
                f"qui n'existe pas dans config.yaml > categories.")

        sens = str(r.get("sens", "tous")).lower()
        if sens not in {"debit", "credit", "tous"}:
            raise ErreurConfig(
                f"{chemin} : regle '{nom}' -> sens '{sens}' invalide "
                f"(attendu: debit, credit ou tous).")

        motifs = []
        for expr in (r.get("regex") or []):
            try:
                motifs.append(re.compile(expr))
            except re.error as exc:
                raise ErreurConfig(
                    f"{chemin} : regle '{nom}' -> regex invalide {expr!r} ({exc}).") from exc

        regles.append(Regle(
            nom=nom,
            categorie=categorie,
            priorite=int(r.get("priorite", 50)),
            # Les mots-cles sont compares a un libelle deja normalise
            mots_cles=[str(m).upper() for m in (r.get("mots_cles") or [])],
            regex=motifs,
            sens=sens,
            min_montant=(float(r["min_montant"]) if r.get("min_montant") is not None else None),
            max_montant=(float(r["max_montant"]) if r.get("max_montant") is not None else None),
        ))

    regles.sort(key=lambda x: -x.priorite)
    return regles


NOM_PERSONNALISATION = "personnalisation.yaml"


def fusionner_personnalisation(brut: dict, perso: dict) -> dict:
    """Applique personnalisation.yaml par-dessus config.yaml.

    - categories : ajout de nouvelles, surcharge champ par champ des existantes ;
    - budgets    : surcharge cle par cle (null = plus de budget) ;
    - budgets_dates : changements dates, fusionnes mois par mois ;
    - alertes    : surcharge cle par cle ;
    - mobile     : surcharge cle par cle (copie hors ligne du telephone).
    config.yaml n'est jamais reecrit : ses commentaires restent intacts.
    """
    fusion = dict(brut)
    categories = {cle: dict(meta) for cle, meta in (brut.get("categories") or {}).items()}
    for cle, meta in (perso.get("categories") or {}).items():
        categories.setdefault(cle, {}).update(meta or {})
    fusion["categories"] = categories

    budgets = dict(brut.get("budgets") or {})
    budgets.update(perso.get("budgets") or {})
    fusion["budgets"] = budgets

    dates: dict[str, dict] = {}
    for source, contenu in (("config.yaml", brut.get("budgets_dates")),
                            ("personnalisation.yaml", perso.get("budgets_dates"))):
        if contenu is None:
            continue
        if not isinstance(contenu, dict):
            raise ErreurConfig(f"{source} : budgets_dates doit associer des catégories "
                               f"à {{AAAA-MM: montant}}.")
        for cle, mois in contenu.items():
            if mois is None:
                # null pour une categorie : oublier TOUS ses changements dates,
                # y compris ceux ecrits dans config.yaml (« pour tous les mois »).
                dates.pop(cle, None)
                continue
            if not isinstance(mois, dict):
                raise ErreurConfig(f"{source} : budgets_dates.{cle} doit associer des "
                                   f"mois (AAAA-MM) à des montants.")
            dates.setdefault(cle, {}).update(mois)
    fusion["budgets_dates"] = {cle: mois for cle, mois in dates.items() if mois}

    alertes = dict(brut.get("alertes") or {})
    alertes.update(perso.get("alertes") or {})
    fusion["alertes"] = alertes

    mobile = dict(brut.get("mobile") or {})
    mobile.update(perso.get("mobile") or {})
    fusion["mobile"] = mobile
    return fusion


def charger(chemin_config: Path | None = None,
            chemin_regles: Path | None = None,
            chemin_perso: Path | None = None) -> Config:
    """Charge, valide et renvoie la configuration complete."""
    chemin_config = Path(chemin_config or DOSSIER_CONFIG / "config.yaml")
    chemin_regles = Path(chemin_regles or DOSSIER_CONFIG / "rules.yaml")
    chemin_perso = Path(chemin_perso or chemin_config.parent / NOM_PERSONNALISATION)

    for chemin in (chemin_config, chemin_regles):
        if not chemin.exists():
            raise ErreurConfig(f"Fichier de configuration introuvable : {chemin}")

    with open(chemin_config, encoding="utf-8") as f:
        brut = yaml.safe_load(f) or {}
    with open(chemin_regles, encoding="utf-8") as f:
        regles_brutes = yaml.safe_load(f) or {}

    categories_de_base = frozenset((brut.get("categories") or {}).keys())
    if chemin_perso.exists():
        with open(chemin_perso, encoding="utf-8") as f:
            perso = yaml.safe_load(f) or {}
        if not isinstance(perso, dict):
            raise ErreurConfig(f"{chemin_perso} : contenu illisible.")
        try:
            brut = fusionner_personnalisation(brut, perso)
        except ErreurConfig as exc:
            raise ErreurConfig(f"{chemin_perso} : {exc}") from exc
        except (TypeError, ValueError, AttributeError) as exc:
            # Fichier modifie a la main avec une structure inattendue : message
            # clair et ancienne configuration conservee, jamais une page 500.
            raise ErreurConfig(f"{chemin_perso} : structure invalide ({exc}).") from exc

    categories = brut.get("categories")
    if not categories:
        raise ErreurConfig(f"{chemin_config} : aucune categorie definie.")

    for cle, meta in categories.items():
        if not isinstance(meta, dict):
            raise ErreurConfig(f"{chemin_config} : categorie '{cle}' mal formee.")
        type_cat = meta.get("type", "depense")
        if type_cat not in TYPES_CATEGORIE:
            raise ErreurConfig(
                f"{chemin_config} : categorie '{cle}' -> type '{type_cat}' invalide "
                f"(attendu: {', '.join(sorted(TYPES_CATEGORIE))}).")
        if meta.get("capital_initial") is not None:
            try:
                ok = float(meta["capital_initial"]) >= 0
            except (TypeError, ValueError):
                ok = False
            if not ok:
                raise ErreurConfig(
                    f"{chemin_config} : categorie '{cle}' -> capital_initial "
                    f"invalide ({meta['capital_initial']!r}), attendu un montant >= 0.")

    if CATEGORIE_DEFAUT not in categories:
        raise ErreurConfig(
            f"{chemin_config} : la categorie technique '{CATEGORIE_DEFAUT}' est "
            f"obligatoire (elle recoit les transactions non reconnues).")

    for cle in (brut.get("budgets") or {}):
        if cle not in categories:
            raise ErreurConfig(
                f"{chemin_config} : budget defini pour '{cle}' qui n'est pas "
                f"une categorie connue.")

    for cle, dates in (brut.get("budgets_dates") or {}).items():
        if cle not in categories:
            raise ErreurConfig(
                f"{chemin_config} : budget date pour '{cle}' qui n'est pas "
                f"une categorie connue.")
        if not isinstance(dates, dict):
            raise ErreurConfig(f"{chemin_config} : budgets_dates.{cle} doit associer "
                               f"des mois (AAAA-MM) a des montants.")
        for mois, montant in dates.items():
            if not MOIS_VALIDE.match(str(mois)):
                raise ErreurConfig(f"{chemin_config} : budgets_dates.{cle} : mois "
                                   f"'{mois}' invalide (attendu AAAA-MM).")
            if montant is None:
                continue
            try:
                ok = float(montant) >= 0
            except (TypeError, ValueError):
                ok = False
            if not ok:
                raise ErreurConfig(f"{chemin_config} : budgets_dates.{cle}.{mois} : "
                                   f"montant invalide ({montant!r}).")

    regles = _compiler_regles(regles_brutes, set(categories), chemin_regles)

    cfg = Config(brut=brut, regles=regles,
                 chemin_config=chemin_config, chemin_regles=chemin_regles,
                 chemin_perso=chemin_perso, categories_de_base=categories_de_base)
    cfg.empreinte = cfg._empreinte_fichiers()

    if not 0 < cfg.seuil_warning <= cfg.seuil_alerte:
        raise ErreurConfig(
            f"{chemin_config} : il faut 0 < seuil_warning <= seuil_alerte "
            f"(actuellement {cfg.seuil_warning} et {cfg.seuil_alerte}).")

    distant = cfg.acces_distant
    try:
        port_distant = int(distant.get("port", 8766))
    except (TypeError, ValueError):
        raise ErreurConfig(f"{chemin_config} : acces_distant.port doit etre un entier.")
    if not 1024 <= port_distant <= 65535 or port_distant == int(cfg.web.get("port", 8765)):
        raise ErreurConfig(
            f"{chemin_config} : acces_distant.port ({port_distant}) doit etre entre "
            f"1024 et 65535 et different de web.port.")
    if not isinstance(distant.get("utilisateurs_autorises") or [], list):
        raise ErreurConfig(
            f"{chemin_config} : acces_distant.utilisateurs_autorises doit etre une liste.")

    if not isinstance(cfg.mobile.get("copie_hors_ligne"), bool):
        raise ErreurConfig(
            f"{chemin_config} : mobile.copie_hors_ligne doit valoir true ou false.")

    host = str(cfg.web.get("host", "127.0.0.1"))
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ErreurConfig(
            f"{chemin_config} : web.host vaut '{host}'. BudgetBot refuse de "
            f"servir tes donnees bancaires ailleurs que sur la boucle locale. "
            f"Remets 127.0.0.1.")

    return cfg


def preparer_dossiers() -> None:
    """Cree les dossiers de travail si besoin (idempotent)."""
    for dossier in (DOSSIER_DATA, DOSSIER_IMPORTS, DOSSIER_RAPPORTS, DOSSIER_MODELES):
        dossier.mkdir(parents=True, exist_ok=True)
