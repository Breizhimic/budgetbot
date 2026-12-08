"""Memoire de l'agent : transforme les corrections manuelles en regles durables.

Deux mecanismes complementaires :

* regles apprises (SQLite)  -> deterministe, immediat, lisible, revocable.
  C'est le mecanisme principal : corriger "SNCF CONNECT" une fois suffit pour
  que tous les prochains releves le classent pareil.

* classifieur scikit-learn  -> generalise aux libelles JAMAIS vus, en apprenant
  la forme des mots ("BOULANGERIE X" ressemble a "BOULANGERIE Y").
  Strictement optionnel : sans scikit-learn, tout le reste fonctionne.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from . import stockage
from .configuration import CATEGORIE_DEFAUT, Config, chemin_modele


@dataclass
class ResultatValidation:
    validees: int = 0
    corrigees: int = 0
    regles_creees: int = 0
    regles_mises_a_jour: int = 0
    propagees: int = 0
    ignorees: list[str] = field(default_factory=list)


def valider_transactions(conn: sqlite3.Connection, config: Config,
                         choix: list[dict],
                         propager: bool = True) -> ResultatValidation:
    """Enregistre les decisions de l'utilisateur et en tire des regles.

    ``choix`` : liste de dicts {uid, categorie}. Toute transaction absente de
    la liste reste a valider.

    Une regle apprise est creee quand :
      - l'utilisateur a CHANGE la categorie proposee (correction explicite), ou
      - il a CONFIRME une proposition peu fiable (source ml ou defaut), ce qui
        vaut validation d'un cas que le moteur ne savait pas trancher.

    Confirmer une regle de config.yaml n'apprend rien : la regle existe deja.
    """
    resultat = ResultatValidation()

    for item in choix:
        uid = item.get("uid")
        categorie = item.get("categorie")

        if not uid or not categorie:
            continue
        if categorie not in config.categories:
            resultat.ignorees.append(f"{uid} : categorie inconnue '{categorie}'")
            continue

        tx = stockage.transaction(conn, uid)
        if tx is None:
            resultat.ignorees.append(f"{uid} : operation introuvable")
            continue

        ancienne = tx["categorie"]
        source_proposee = tx["source"]
        a_change = categorie != ancienne

        if a_change:
            stockage.journaliser_correction(
                conn, uid, tx["signature"], ancienne, categorie, source_proposee)
            resultat.corrigees += 1

        stockage.maj_categorie(
            conn, uid, categorie,
            source="manuel" if a_change else (source_proposee or "manuel"),
            confiance=1.0, statut="valide",
            detail="corrige a la main" if a_change else tx["detail"])
        resultat.validees += 1

        # --- apprentissage -------------------------------------------------
        merite_regle = a_change or source_proposee in ("ml", "defaut")
        signature = (tx["signature"] or "").strip()

        if merite_regle and signature and categorie != CATEGORIE_DEFAUT:
            etat = stockage.upsert_regle_apprise(conn, signature, categorie)
            if etat == "creee":
                resultat.regles_creees += 1
            elif etat == "maj":
                resultat.regles_mises_a_jour += 1

            if propager and a_change:
                # Les autres lignes du meme commercant encore en attente
                # suivent la correction, sans toucher au deja-valide.
                # La ligne courante vient de passer en 'valide' sur cette
                # meme connexion : elle est deja hors du filtre, rien a deduire.
                resultat.propagees += stockage.recategoriser_signature(
                    conn, signature, categorie, seulement_a_valider=True)

    conn.commit()
    return resultat


def apprendre_motif(conn: sqlite3.Connection, config: Config,
                    motif: str, categorie: str) -> str:
    """Ajoute une regle apprise de type 'contient' (ex: tout ce qui contient SNCF).

    Plus large qu'une signature exacte : utile pour un commercant dont le
    libelle varie (numero de magasin, ville, reference de commande).
    """
    motif = (motif or "").strip().upper()
    if not motif:
        return "ignoree"
    if categorie not in config.categories:
        raise ValueError(f"Categorie inconnue : {categorie}")
    return stockage.upsert_regle_apprise(conn, motif, categorie, type_motif="contient")


# ---------------------------------------------------------------------------
# Classifieur optionnel
# ---------------------------------------------------------------------------
def sklearn_disponible() -> bool:
    try:
        import sklearn  # noqa: F401
        import joblib   # noqa: F401
        return True
    except ImportError:
        return False


def reentrainer(conn: sqlite3.Connection, config: Config,
                verbeux: bool = False) -> dict:
    """Reentraine le classifieur de secours sur l'historique valide.

    Retourne un dict d'etat exploitable par la CLI ; ne leve jamais d'exception
    pour une raison "normale" (pas assez de donnees, sklearn absent).
    """
    cfg = config.ml
    if not cfg.get("actif", True):
        return {"statut": "desactive",
                "message": "classifieur desactive dans config.yaml"}

    if not sklearn_disponible():
        return {"statut": "indisponible",
                "message": "scikit-learn / joblib non installes "
                           "(pip install scikit-learn joblib) - "
                           "BudgetBot continue avec les regles seules"}

    lignes = stockage.transactions_validees(conn)
    textes = [(r["signature"] or "").strip() for r in lignes]
    etiquettes = [r["categorie"] for r in lignes]
    garder = [i for i, t in enumerate(textes) if t]
    textes = [textes[i] for i in garder]
    etiquettes = [etiquettes[i] for i in garder]

    min_ex = int(cfg.get("min_exemples", 40))
    min_cat = int(cfg.get("min_categories", 3))

    if len(textes) < min_ex or len(set(etiquettes)) < min_cat:
        return {"statut": "insuffisant",
                "message": (f"{len(textes)} exemples valides / "
                            f"{len(set(etiquettes))} categories - il en faut "
                            f"{min_ex} et {min_cat}. Le classifieur s'activera "
                            f"tout seul quand tu auras valide assez de releves."),
                "exemples": len(textes)}

    # Certaines classes peuvent n'avoir qu'un exemple : on les garde quand meme,
    # LogisticRegression le tolere (pas de split stratifie ici).
    from joblib import dump
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    modele = Pipeline([
        # char_wb : robuste au bruit des libelles bancaires (abreviations,
        # numeros de magasin) la ou un decoupage en mots echouerait.
        ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5),
                                  min_df=1, sublinear_tf=True, lowercase=True)),
        ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", C=4.0)),
    ])
    modele.fit(textes, etiquettes)

    cible = chemin_modele(stockage.chemin_base(conn))
    if cible is None:
        return {"statut": "non_persiste",
                "message": "base en memoire : modele entraine mais non sauvegarde"}
    cible.parent.mkdir(parents=True, exist_ok=True)
    dump(modele, cible)

    # Justesse sur le jeu d'apprentissage : indicateur de sante du modele,
    # PAS une mesure de generalisation (les memes lignes servent aux deux).
    predictions = modele.predict(textes)
    justesse = sum(p == e for p, e in zip(predictions, etiquettes)) / len(etiquettes)
    return {"statut": "entraine",
            "message": (f"classifieur reentraine sur {len(textes)} operations "
                        f"et {len(set(etiquettes))} categories"),
            "exemples": len(textes),
            "categories": len(set(etiquettes)),
            "justesse_apprentissage": round(justesse, 3),
            "chemin": str(cible)}
