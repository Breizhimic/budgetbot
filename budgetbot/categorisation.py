"""Moteur de categorisation.

Cascade de decision, du plus fiable au moins fiable :

  1. regle APPRISE sur signature exacte   -> confiance 1.00, source "appris"
  2. regle APPRISE de type "contient"     -> confiance 0.95, source "appris"
  3. regle de config/rules.yaml           -> confiance 0.90, source "regle"
  4. classifieur ML (optionnel)           -> confiance = probabilite, source "ml"
  5. rien ne matche                       -> "a_classer", confiance 0.00

Le classifieur n'est jamais obligatoire : sans scikit-learn installe, ou sans
assez d'historique valide, l'etape 4 est simplement sautee.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import stockage
from .configuration import CATEGORIE_DEFAUT, Config, chemin_modele
from .normalisation import normaliser, signature as calcul_signature

CONFIANCE_APPRIS = 1.00
CONFIANCE_APPRIS_CONTIENT = 0.95
CONFIANCE_REGLE = 0.90


@dataclass
class Decision:
    categorie: str
    source: str          # appris | regle | ml | defaut
    confiance: float
    detail: str          # d'ou vient la decision, affiche dans l'interface


def charger_modele(chemin: Path | None):
    """Charge le classifieur s'il existe. Retourne None si indisponible."""
    if chemin is None or not Path(chemin).exists():
        return None
    try:
        import joblib
        return joblib.load(chemin)
    except Exception:
        # Modele corrompu ou scikit-learn absent/incompatible : on degrade
        # proprement vers regles seules plutot que de planter l'import.
        return None


class Categoriseur:
    """Applique la cascade de decision a une transaction."""

    def __init__(self, config: Config, conn: sqlite3.Connection,
                 utiliser_ml: bool = True):
        self.config = config
        self.regles = config.regles                      # deja triees par priorite

        rows = stockage.regles_apprises(conn)
        self.apprises_signature: dict[str, str] = {
            r["motif"]: r["categorie"] for r in rows if r["type_motif"] == "signature"}
        # Les motifs "contient" sont testes du plus long au plus court :
        # le plus specifique doit gagner.
        self.apprises_contient: list[tuple[str, str]] = sorted(
            ((r["motif"], r["categorie"]) for r in rows if r["type_motif"] == "contient"),
            key=lambda x: -len(x[0]))

        self.modele = None
        cfg_ml = config.ml
        if utiliser_ml and cfg_ml.get("actif", True):
            self.modele = charger_modele(
                chemin_modele(stockage.chemin_base(conn)))
        self.seuil_ml = float(cfg_ml.get("seuil_confiance", 0.65))

        self.categories_valides = set(config.categories)

    # ------------------------------------------------------------------
    def categoriser(self, libelle: str, montant: float) -> Decision:
        sig = calcul_signature(libelle)
        norm = normaliser(libelle)

        # 1. Signature exacte deja corrigee par l'utilisateur
        if sig:
            categorie = self.apprises_signature.get(sig)
            if categorie and categorie in self.categories_valides:
                return Decision(categorie, "appris", CONFIANCE_APPRIS,
                                f"regle apprise sur « {sig} »")

        # 2. Motif appris de type "contient"
        for motif, categorie in self.apprises_contient:
            if categorie not in self.categories_valides:
                continue
            if motif in norm or (sig and motif in sig):
                return Decision(categorie, "appris", CONFIANCE_APPRIS_CONTIENT,
                                f"motif appris « {motif} »")

        # 3. Regles de configuration, par priorite decroissante
        for regle in self.regles:
            if regle.correspond(norm, montant):
                return Decision(regle.categorie, "regle", CONFIANCE_REGLE,
                                f"regle « {regle.nom} » (priorite {regle.priorite})")

        # 4. Classifieur de secours
        if self.modele is not None and sig:
            decision = self._predire(sig, norm)
            if decision is not None:
                return decision

        # 5. Abandon assume : passe en revue manuelle
        return Decision(CATEGORIE_DEFAUT, "defaut", 0.0, "aucune regle ne correspond")

    # ------------------------------------------------------------------
    def _predire(self, sig: str, norm: str) -> Decision | None:
        texte = sig or norm
        try:
            probas = self.modele.predict_proba([texte])[0]
            classes = list(self.modele.classes_)
        except Exception:
            return None

        meilleur = max(range(len(probas)), key=lambda i: probas[i])
        categorie, proba = classes[meilleur], float(probas[meilleur])

        if categorie not in self.categories_valides:
            return None
        if proba < self.seuil_ml:
            return Decision(CATEGORIE_DEFAUT, "defaut", proba,
                            f"modele incertain ({categorie} a {proba:.0%}, "
                            f"seuil {self.seuil_ml:.0%})")
        return Decision(categorie, "ml", proba,
                        f"classifieur ({proba:.0%} de confiance)")


def categoriser_lot(lignes: list[dict], config: Config,
                    conn: sqlite3.Connection) -> tuple[list[dict], dict]:
    """Categorise une liste de transactions issues de l'ingestion.

    Enrichit chaque dict avec categorie / source / confiance / detail / statut
    et renvoie un compteur par source pour le resume CLI.
    """
    moteur = Categoriseur(config, conn)
    compteur = {"appris": 0, "regle": 0, "ml": 0, "defaut": 0}

    for ligne in lignes:
        decision = moteur.categoriser(ligne["libelle"], ligne["montant"])
        ligne["categorie"] = decision.categorie
        ligne["source"] = decision.source
        ligne["confiance"] = round(decision.confiance, 4)
        ligne["detail"] = decision.detail
        # Tout passe par la validation manuelle : rien n'est definitif a l'import.
        ligne["statut"] = "a_valider"
        compteur[decision.source] = compteur.get(decision.source, 0) + 1

    return lignes, compteur
