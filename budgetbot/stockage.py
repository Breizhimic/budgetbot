"""Persistance SQLite : transactions, imports, regles apprises, corrections.

La base vit dans data/budgetbot.db et ne sort jamais de la machine.
Toutes les dates sont stockees en ISO (YYYY-MM-DD), le mois en YYYY-MM.
Convention de signe : montant NEGATIF = depense, POSITIF = entree d'argent.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .configuration import CHEMIN_DB, CATEGORIE_DEFAUT, MOIS_VALIDE

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    uid          TEXT PRIMARY KEY,
    date_op      TEXT NOT NULL,
    mois         TEXT NOT NULL,
    libelle      TEXT NOT NULL,
    signature    TEXT NOT NULL,
    montant      REAL NOT NULL,
    compte       TEXT NOT NULL,
    categorie    TEXT NOT NULL DEFAULT 'a_classer',
    source       TEXT NOT NULL DEFAULT 'defaut',
    confiance    REAL NOT NULL DEFAULT 0.0,
    detail       TEXT,
    statut       TEXT NOT NULL DEFAULT 'a_valider',
    import_id    INTEGER,
    cree_le      TEXT NOT NULL,
    maj_le       TEXT NOT NULL,
    exclue       INTEGER NOT NULL DEFAULT 0,      -- 0 comptee, 1 non comptee, 2 supprimee
    FOREIGN KEY (import_id) REFERENCES imports(id)
);
CREATE INDEX IF NOT EXISTS idx_tx_mois       ON transactions(mois);
CREATE INDEX IF NOT EXISTS idx_tx_statut     ON transactions(statut);
CREATE INDEX IF NOT EXISTS idx_tx_categorie  ON transactions(categorie);
CREATE INDEX IF NOT EXISTS idx_tx_signature  ON transactions(signature);

CREATE TABLE IF NOT EXISTS imports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    fichier      TEXT NOT NULL,
    empreinte    TEXT NOT NULL,
    nb_lignes    INTEGER NOT NULL DEFAULT 0,
    nb_nouvelles INTEGER NOT NULL DEFAULT 0,
    nb_doublons  INTEGER NOT NULL DEFAULT 0,
    date_debut   TEXT,
    date_fin     TEXT,
    cree_le      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS regles_apprises (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    motif        TEXT NOT NULL,
    type_motif   TEXT NOT NULL DEFAULT 'signature',   -- signature | contient
    categorie    TEXT NOT NULL,
    occurrences  INTEGER NOT NULL DEFAULT 1,
    cree_le      TEXT NOT NULL,
    maj_le       TEXT NOT NULL,
    UNIQUE(motif, type_motif)
);

CREATE TABLE IF NOT EXISTS corrections (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                TEXT NOT NULL,
    signature          TEXT NOT NULL,
    ancienne_categorie TEXT,
    nouvelle_categorie TEXT NOT NULL,
    source_proposee    TEXT,
    cree_le            TEXT NOT NULL
);
"""


# Etat de comptage d'une operation (colonne `exclue`).
COMPTEE, NON_COMPTEE, SUPPRIMEE = 0, 1, 2

# Toute somme (totaux, budgets, graphiques, bilans, comparaisons) lit `comptees` ;
# toute liste lit `visibles`. Une operation supprimee reste en base : sans elle,
# reimporter le meme releve la ferait revenir.
VUES = """
CREATE VIEW IF NOT EXISTS comptees AS SELECT * FROM transactions WHERE exclue = 0;
CREATE VIEW IF NOT EXISTS visibles AS SELECT * FROM transactions WHERE exclue < 2;
"""


def chemin_base(conn: sqlite3.Connection) -> str | None:
    """Fichier SQLite derriere cette connexion (None si base en memoire)."""
    row = conn.execute("PRAGMA database_list").fetchone()
    fichier = (row["file"] if row else "") or ""
    return fichier or None


def _maintenant() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connexion(chemin: Path | None = None) -> sqlite3.Connection:
    """Ouvre la base (la cree au besoin) et applique le schema."""
    chemin = Path(chemin or CHEMIN_DB)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(chemin)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    # Base d'une version precedente : colonne ajoutee, tout reste compte.
    colonnes = {r["name"] for r in conn.execute("PRAGMA table_info(transactions)")}
    if "exclue" not in colonnes:
        conn.execute("ALTER TABLE transactions ADD COLUMN exclue INTEGER NOT NULL DEFAULT 0")
    conn.executescript(VUES)
    conn.commit()
    return conn


def changer_comptage(conn: sqlite3.Connection, uids: Sequence[str], etat: int) -> int:
    """Passe ces operations a COMPTEE, NON_COMPTEE ou SUPPRIMEE. Retourne le
    nombre d'operations reellement changees (maj_le suit : les bilans en cache
    de ces mois sont refaits)."""
    if etat not in (COMPTEE, NON_COMPTEE, SUPPRIMEE):
        raise ValueError(f"Etat de comptage inconnu : {etat}")
    uids = list(dict.fromkeys(uids))
    if not uids:
        return 0
    marques = ",".join("?" * len(uids))
    n = conn.execute(
        f"UPDATE transactions SET exclue=?, maj_le=? WHERE uid IN ({marques}) AND exclue<>?",
        [etat, _maintenant(), *uids, etat]).rowcount
    conn.commit()
    return n


def non_comptees_par_categorie(conn: sqlite3.Connection,
                               liste_mois: Sequence[str]) -> dict[str, dict]:
    """{categorie: {nb, net}} des operations non comptees de ces mois."""
    liste = list(liste_mois)
    if not liste:
        return {}
    marques = ",".join("?" * len(liste))
    return {r["categorie"]: {"nb": int(r["nb"]), "net": float(r["net"] or 0.0)}
            for r in conn.execute(
                "SELECT categorie, COUNT(*) nb, SUM(montant) net FROM transactions "
                f"WHERE exclue = {NON_COMPTEE} AND mois IN ({marques}) GROUP BY categorie",
                liste)}


# ---------------------------------------------------------------------------
# Imports
# ---------------------------------------------------------------------------
def enregistrer_import(conn: sqlite3.Connection, fichier: str, empreinte: str,
                       nb_lignes: int, date_debut: str | None,
                       date_fin: str | None) -> int:
    cur = conn.execute(
        "INSERT INTO imports (fichier, empreinte, nb_lignes, date_debut, date_fin, cree_le)"
        " VALUES (?,?,?,?,?,?)",
        (fichier, empreinte, nb_lignes, date_debut, date_fin, _maintenant()))
    conn.commit()
    return int(cur.lastrowid)


def cloturer_import(conn: sqlite3.Connection, import_id: int,
                    nb_nouvelles: int, nb_doublons: int) -> None:
    conn.execute("UPDATE imports SET nb_nouvelles=?, nb_doublons=? WHERE id=?",
                 (nb_nouvelles, nb_doublons, import_id))
    conn.commit()


def import_deja_vu(conn: sqlite3.Connection, empreinte: str) -> sqlite3.Row | None:
    """Retourne l'import precedent ayant exactement le meme contenu, s'il existe."""
    return conn.execute(
        "SELECT * FROM imports WHERE empreinte=? ORDER BY id DESC LIMIT 1",
        (empreinte,)).fetchone()


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------
def inserer_transactions(conn: sqlite3.Connection, lignes: Sequence[dict],
                         import_id: int) -> tuple[int, int]:
    """Insere les transactions en ignorant les doublons (uid deja present).

    Retourne (nb_nouvelles, nb_doublons).
    """
    maintenant = _maintenant()
    nouvelles = 0
    for ligne in lignes:
        cur = conn.execute(
            "INSERT OR IGNORE INTO transactions "
            "(uid, date_op, mois, libelle, signature, montant, compte, categorie,"
            " source, confiance, detail, statut, import_id, cree_le, maj_le) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ligne["uid"], ligne["date_op"], ligne["mois"], ligne["libelle"],
             ligne["signature"], ligne["montant"], ligne["compte"],
             ligne.get("categorie", CATEGORIE_DEFAUT), ligne.get("source", "defaut"),
             ligne.get("confiance", 0.0), ligne.get("detail"),
             ligne.get("statut", "a_valider"), import_id, maintenant, maintenant))
        nouvelles += cur.rowcount
    conn.commit()
    return nouvelles, len(lignes) - nouvelles


def uids_existants(conn: sqlite3.Connection, uids: Iterable[str]) -> set[str]:
    uids = list(uids)
    trouves: set[str] = set()
    for i in range(0, len(uids), 500):          # SQLite limite le nb de parametres
        lot = uids[i:i + 500]
        marques = ",".join("?" * len(lot))
        rows = conn.execute(
            f"SELECT uid FROM transactions WHERE uid IN ({marques})", lot).fetchall()
        trouves.update(r["uid"] for r in rows)
    return trouves


def transactions(conn: sqlite3.Connection, mois: str | None = None,
                 statut: str | None = None,
                 import_id: int | None = None) -> list[sqlite3.Row]:
    clauses, params = [], []
    if mois:
        clauses.append("mois = ?")
        params.append(mois)
    if statut:
        clauses.append("statut = ?")
        params.append(statut)
    if import_id is not None:
        clauses.append("import_id = ?")
        params.append(import_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return conn.execute(
        f"SELECT * FROM visibles {where} ORDER BY signature, date_op, uid",
        params).fetchall()


def transaction(conn: sqlite3.Connection, uid: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM transactions WHERE uid=?", (uid,)).fetchone()


def maj_categorie(conn: sqlite3.Connection, uid: str, categorie: str,
                  source: str, confiance: float, statut: str,
                  detail: str | None = None) -> None:
    conn.execute(
        "UPDATE transactions SET categorie=?, source=?, confiance=?, statut=?,"
        " detail=?, maj_le=? WHERE uid=?",
        (categorie, source, confiance, statut, detail, _maintenant(), uid))


def recategoriser_signature(conn: sqlite3.Connection, signature: str,
                            categorie: str, seulement_a_valider: bool = True) -> int:
    """Applique une categorie a toutes les transactions d'un meme commercant.

    Par defaut on ne touche pas aux lignes deja validees a la main : une
    correction passee reste prioritaire sur une propagation automatique.
    """
    filtre = "AND statut = 'a_valider'" if seulement_a_valider else ""
    cur = conn.execute(
        f"UPDATE transactions SET categorie=?, source='appris', confiance=1.0,"
        f" detail='propagation', maj_le=? WHERE signature=? {filtre}",
        (categorie, _maintenant(), signature))
    conn.commit()
    return cur.rowcount


def reclasser_libelle_partout(conn: sqlite3.Connection, signature: str,
                              categorie: str) -> int:
    """Applique une categorie a TOUTES les operations d'un libelle, validees comprises.

    Choix explicite de l'utilisateur (case a cocher) : contrairement a la
    propagation automatique, on touche aussi aux lignes deja validees. Le statut
    de chaque ligne est conserve. Retourne le nombre de lignes modifiees.
    """
    cur = conn.execute(
        "UPDATE transactions SET categorie=?, source='manuel', confiance=1.0, "
        "detail='reclasse avec les operations du meme libelle', maj_le=? "
        "WHERE signature=? AND categorie<>?",
        (categorie, _maintenant(), signature, categorie))
    conn.commit()
    return cur.rowcount


def nb_a_valider(conn: sqlite3.Connection, mois: str | None = None) -> int:
    if mois:
        row = conn.execute(
            "SELECT COUNT(*) n FROM visibles WHERE statut='a_valider' AND mois=?",
            (mois,)).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) n FROM visibles WHERE statut='a_valider'").fetchone()
    return int(row["n"])


def mois_disponibles(conn: sqlite3.Connection) -> list[str]:
    """Mois presents en base, du plus recent au plus ancien.

    Sans les mois impossibles (« 9999-12 », importe par une ancienne version) :
    le plus recent deviendrait la periode par defaut et casserait les pages.
    Ces operations sont signalees a part (operations_date_impossible).
    """
    rows = conn.execute(
        "SELECT DISTINCT mois FROM visibles ORDER BY mois DESC").fetchall()
    return [r["mois"] for r in rows if MOIS_VALIDE.match(r["mois"])]


def _mois_impossibles(conn: sqlite3.Connection) -> list[str]:
    return [r["mois"] for r in conn.execute("SELECT DISTINCT mois FROM visibles")
            if not MOIS_VALIDE.match(r["mois"])]


def operations_date_impossible(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Operations qui ne tombent dans aucune periode (annee hors 1900-2999)."""
    mois = _mois_impossibles(conn)
    if not mois:
        return []
    marques = ",".join("?" * len(mois))
    return conn.execute(
        f"SELECT * FROM visibles WHERE mois IN ({marques}) ORDER BY date_op, uid",
        mois).fetchall()


def supprimer_operations_date_impossible(conn: sqlite3.Connection) -> int:
    """Supprime ces operations, et elles seules. Retourne leur nombre."""
    mois = _mois_impossibles(conn)
    if not mois:
        return 0
    marques = ",".join("?" * len(mois))
    n = conn.execute(f"DELETE FROM transactions WHERE mois IN ({marques})", mois).rowcount
    conn.commit()
    return n


def transactions_validees(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Jeu d'entrainement du classifieur : uniquement du valide non technique."""
    return conn.execute(
        "SELECT signature, libelle, montant, categorie FROM visibles "
        "WHERE statut='valide' AND categorie <> ? AND signature <> ''",
        (CATEGORIE_DEFAUT,)).fetchall()


# ---------------------------------------------------------------------------
# Regles apprises
# ---------------------------------------------------------------------------
def regles_apprises(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM regles_apprises ORDER BY type_motif, occurrences DESC, motif"
    ).fetchall()


def upsert_regle_apprise(conn: sqlite3.Connection, motif: str, categorie: str,
                         type_motif: str = "signature") -> str:
    """Cree ou met a jour une regle apprise. Retourne 'creee' | 'maj' | 'ignoree'."""
    motif = (motif or "").strip()
    if not motif:
        return "ignoree"

    existante = conn.execute(
        "SELECT * FROM regles_apprises WHERE motif=? AND type_motif=?",
        (motif, type_motif)).fetchone()
    maintenant = _maintenant()

    if existante is None:
        conn.execute(
            "INSERT INTO regles_apprises (motif, type_motif, categorie, occurrences,"
            " cree_le, maj_le) VALUES (?,?,?,1,?,?)",
            (motif, type_motif, categorie, maintenant, maintenant))
        conn.commit()
        return "creee"

    if existante["categorie"] == categorie:
        conn.execute(
            "UPDATE regles_apprises SET occurrences=occurrences+1, maj_le=? WHERE id=?",
            (maintenant, existante["id"]))
        conn.commit()
        return "maj"

    # La categorie a change : la derniere volonte de l'utilisateur gagne,
    # et le compteur repart de 1 pour refleter la nouvelle regle.
    conn.execute(
        "UPDATE regles_apprises SET categorie=?, occurrences=1, maj_le=? WHERE id=?",
        (categorie, maintenant, existante["id"]))
    conn.commit()
    return "maj"


def supprimer_regle_apprise(conn: sqlite3.Connection, regle_id: int) -> None:
    conn.execute("DELETE FROM regles_apprises WHERE id=?", (regle_id,))
    conn.commit()


def journaliser_correction(conn: sqlite3.Connection, uid: str, signature: str,
                           ancienne: str | None, nouvelle: str,
                           source_proposee: str | None) -> None:
    conn.execute(
        "INSERT INTO corrections (uid, signature, ancienne_categorie,"
        " nouvelle_categorie, source_proposee, cree_le) VALUES (?,?,?,?,?,?)",
        (uid, signature, ancienne, nouvelle, source_proposee, _maintenant()))


def derniers_imports(conn: sqlite3.Connection, limite: int = 10) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM imports ORDER BY id DESC LIMIT ?", (limite,)).fetchall()


def vider(conn: sqlite3.Connection, tout: bool = False) -> dict[str, int]:
    """Efface les donnees de la base. Retourne le compte de ce qui est parti.

    Par defaut on garde les regles apprises et le journal des corrections :
    c'est la memoire de l'agent, elle a couté du temps de relecture et reste
    valable meme sur un jeu de transactions entierement nouveau.
    ``tout=True`` remet vraiment tout a zero.
    """
    compte = {
        "transactions": conn.execute(
            "SELECT COUNT(*) n FROM transactions").fetchone()["n"],
        "imports": conn.execute("SELECT COUNT(*) n FROM imports").fetchone()["n"],
        "regles_apprises": 0,
        "corrections": 0,
    }

    # L'ordre compte : transactions avant imports (cle etrangere).
    conn.execute("DELETE FROM transactions")
    conn.execute("DELETE FROM imports")

    if tout:
        compte["regles_apprises"] = conn.execute(
            "SELECT COUNT(*) n FROM regles_apprises").fetchone()["n"]
        compte["corrections"] = conn.execute(
            "SELECT COUNT(*) n FROM corrections").fetchone()["n"]
        conn.execute("DELETE FROM regles_apprises")
        conn.execute("DELETE FROM corrections")

    conn.commit()
    conn.execute("VACUUM")          # rend l'espace disque, pas seulement les lignes
    return compte


def statistiques(conn: sqlite3.Connection) -> dict:
    total = conn.execute("SELECT COUNT(*) n FROM visibles").fetchone()["n"]
    valide = conn.execute(
        "SELECT COUNT(*) n FROM visibles WHERE statut='valide'").fetchone()["n"]
    regles = conn.execute("SELECT COUNT(*) n FROM regles_apprises").fetchone()["n"]
    corr = conn.execute("SELECT COUNT(*) n FROM corrections").fetchone()["n"]
    return {"transactions": total, "validees": valide,
            "a_valider": total - valide, "regles_apprises": regles,
            "corrections": corr}
