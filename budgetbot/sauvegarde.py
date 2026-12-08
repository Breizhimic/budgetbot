"""Sauvegarde et restauration : changer d'ordinateur sans rien refaire.

Un seul fichier .zip, le meme sous Windows, macOS et Linux :

  sauvegarde.json        application, format, date, nombre d'operations ;
  budgetbot.db           la base : operations, imports, regles apprises,
                         corrections (copie coherente par l'API de SQLite) ;
  personnalisation.yaml  categories, budgets, seuils : les reglages de l'interface ;
  releves/               les releves importes (dossier de depot de la base).

Ni les bilans, ni le classifieur : ils se refont seuls. Ni l'acces depuis le
telephone : il depend de l'ordinateur (« Acces mobile » sur le nouveau).

Ce fichier contient toutes les operations : il se garde comme un releve
bancaire (cle USB, disque externe), jamais sur un service en ligne.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from . import configuration, stockage, systeme
from .configuration import Config

APPLICATION = "BudgetBot"
FORMAT = 1
MANIFESTE = "sauvegarde.json"
BASE = "budgetbot.db"
REGLAGES = "personnalisation.yaml"
RELEVES = "releves/"
TAILLE_MAX = 500 * 1024 * 1024          # une fois decompressee : garde-fou


class ErreurSauvegarde(RuntimeError):
    """Sauvegarde illisible ou restauration refusee ; message pour l'utilisateur."""


@dataclass
class Contenu:
    date: str                   # AAAA-MM-JJ
    operations: int
    regles: int
    derniere: str | None        # date de la derniere operation
    reglages: bool
    releves: int

    def resume(self) -> str:
        texte = f"{self.operations} opération(s)"
        if self.derniere and len(self.derniere) >= 10:
            texte += (f" (jusqu'au {self.derniere[8:10]}/{self.derniere[5:7]}/"
                      f"{self.derniere[:4]})")
        texte += f", {self.regles} règle(s) apprise(s)"
        if self.reglages:
            texte += ", tes catégories, budgets et réglages"
        if self.releves:
            texte += f", {self.releves} relevé(s)"
        return texte


def nom_fichier(jour: date | None = None) -> str:
    return f"budgetbot-sauvegarde-{(jour or date.today()).isoformat()}.zip"


def dossier_sauvegardes(chemin_db: Path | str | None) -> Path:
    """data/sauvegardes, ou a cote de la base d'un profil."""
    base = Path(chemin_db) if chemin_db and str(chemin_db) != ":memory:" else configuration.CHEMIN_DB
    return base.parent / "sauvegardes"


def _compter(conn: sqlite3.Connection) -> tuple[int, int, str | None]:
    """Operations visibles (une base d'une version plus ancienne n'a pas la
    colonne `exclue` : tout y est visible)."""
    try:
        operations, derniere = conn.execute(
            "SELECT COUNT(*), MAX(date_op) FROM transactions WHERE exclue < 2").fetchone()
    except sqlite3.OperationalError:
        operations, derniere = conn.execute(
            "SELECT COUNT(*), MAX(date_op) FROM transactions").fetchone()
    regles = conn.execute("SELECT COUNT(*) FROM regles_apprises").fetchone()[0]
    return int(operations), int(regles), derniere


def creer(conn: sqlite3.Connection, config: Config, destination: Path) -> Contenu:
    """Ecrit la sauvegarde de cette base (et de ses reglages) dans `destination`."""
    chemin_db = stockage.chemin_base(conn)
    releves = configuration.dossier_imports(chemin_db)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partiel = destination.with_name(destination.name + ".partiel")
    with tempfile.TemporaryDirectory(prefix="budgetbot_sauvegarde_") as dossier:
        copie = Path(dossier) / BASE
        cible = sqlite3.connect(copie)
        try:
            conn.backup(cible)
            operations, regles, derniere = _compter(cible)
        finally:
            cible.close()
        fichiers = (sorted(f for f in releves.iterdir() if f.is_file()
                           and not f.name.startswith("."))
                    if releves.is_dir() else [])
        contenu = Contenu(date.today().isoformat(), operations, regles, derniere,
                          Path(config.chemin_perso).is_file(), len(fichiers))
        with zipfile.ZipFile(partiel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFESTE, json.dumps({
                "application": APPLICATION, "format": FORMAT,
                "cree_le": datetime.now().isoformat(timespec="seconds"),
                "systeme": systeme.NOM, **contenu.__dict__}, ensure_ascii=False, indent=1))
            archive.write(copie, BASE)
            if contenu.reglages:
                archive.write(config.chemin_perso, REGLAGES)
            for fichier in fichiers:
                archive.write(fichier, RELEVES + fichier.name)
    os.replace(partiel, destination)
    return contenu


def _ouvrir(chemin_zip: Path) -> tuple[zipfile.ZipFile, dict]:
    if not Path(chemin_zip).is_file() or not zipfile.is_zipfile(chemin_zip):
        raise ErreurSauvegarde("Ce fichier n'est pas une sauvegarde de BudgetBot (.zip).")
    archive = zipfile.ZipFile(chemin_zip)
    try:
        noms = set(archive.namelist())
        if MANIFESTE not in noms or BASE not in noms:
            raise ErreurSauvegarde("Ce fichier .zip n'est pas une sauvegarde de BudgetBot.")
        if sum(i.file_size for i in archive.infolist()) > TAILLE_MAX:
            raise ErreurSauvegarde("Sauvegarde anormalement volumineuse : refusée.")
        try:
            manifeste = json.loads(archive.read(MANIFESTE).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ErreurSauvegarde("Sauvegarde abîmée (description illisible).") from exc
        if not isinstance(manifeste, dict) or manifeste.get("application") != APPLICATION:
            raise ErreurSauvegarde("Ce fichier .zip n'est pas une sauvegarde de BudgetBot.")
        if int(manifeste.get("format", 0) or 0) > FORMAT:
            raise ErreurSauvegarde(
                "Cette sauvegarde vient d'une version plus récente de BudgetBot : installe "
                "d'abord cette version ici.")
    except Exception:
        archive.close()
        raise
    return archive, manifeste


def _extraire_base(archive: zipfile.ZipFile, dossier: Path) -> tuple[Path, tuple]:
    """La base de la sauvegarde, verifiee, dans un fichier temporaire."""
    chemin = dossier / BASE
    chemin.write_bytes(archive.read(BASE))
    try:
        conn = sqlite3.connect(chemin)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ErreurSauvegarde("Sauvegarde abîmée : la base ne passe pas le contrôle.")
            return chemin, _compter(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise ErreurSauvegarde(f"Sauvegarde abîmée : base illisible ({exc}).") from exc


def _releves(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    """(nom dans le zip, nom de fichier) : jamais de chemin, jamais hors du dossier."""
    trouves = []
    for nom in archive.namelist():
        if nom.startswith(RELEVES) and not nom.endswith("/"):
            fichier = Path(nom.replace("\\", "/")).name
            if fichier and not fichier.startswith("."):
                trouves.append((nom, fichier))
    return trouves


def lire(chemin_zip: Path) -> Contenu:
    """Ce que contient une sauvegarde, verifie, sans rien restaurer."""
    archive, manifeste = _ouvrir(chemin_zip)
    with archive, tempfile.TemporaryDirectory(prefix="budgetbot_lecture_") as dossier:
        _, (operations, regles, derniere) = _extraire_base(archive, Path(dossier))
        return Contenu(str(manifeste.get("date") or "")[:10], operations, regles, derniere,
                       REGLAGES in archive.namelist(), len(_releves(archive)))


def restaurer(chemin_zip: Path, conn: sqlite3.Connection, config: Config,
              remplacer: bool = False) -> tuple[Contenu, list[str]]:
    """Remplace la base et les reglages par ceux de la sauvegarde.

    Si la base contient deja des operations, il faut `remplacer=True` ; une
    sauvegarde de l'etat actuel est alors faite d'abord (data/sauvegardes).
    """
    archive, manifeste = _ouvrir(chemin_zip)
    avertissements: list[str] = []
    chemin_db = stockage.chemin_base(conn)
    with archive, tempfile.TemporaryDirectory(prefix="budgetbot_restauration_") as dossier:
        dossier = Path(dossier)
        base, (operations, regles, derniere) = _extraire_base(archive, dossier)

        actuelles = conn.execute("SELECT COUNT(*) FROM visibles").fetchone()[0]
        if actuelles and not remplacer:
            raise ErreurSauvegarde(
                f"BudgetBot contient déjà {actuelles} opération(s) sur cet ordinateur. "
                f"Coche « Remplacer » pour les remplacer par la sauvegarde.")
        if actuelles:
            filet = dossier_sauvegardes(chemin_db) / (
                f"avant-restauration-{datetime.now():%Y-%m-%d-%H%M%S}.zip")
            creer(conn, config, filet)
            avertissements.append(f"Tes données d'avant la restauration sont gardées dans {filet}.")

        # Reglages : verifies avec la configuration de CET ordinateur avant ecriture.
        reglages = REGLAGES in archive.namelist()
        if reglages:
            candidat = dossier / REGLAGES
            candidat.write_bytes(archive.read(REGLAGES))
            try:
                configuration.charger(config.chemin_config, config.chemin_regles, candidat)
            except configuration.ErreurConfig as exc:
                reglages = False
                avertissements.append(f"Réglages de la sauvegarde ignorés ({exc}) : refais "
                                      f"tes budgets dans l'onglet Réglages.")

        # La base : remplacee en place, coherente pour les autres connexions.
        conn.commit()
        source = sqlite3.connect(base)
        try:
            source.backup(conn)
        finally:
            source.close()
        stockage.connexion(chemin_db).close()        # schema d'une version plus ancienne

        if reglages:
            perso = Path(config.chemin_perso)
            provisoire = perso.with_name(perso.name + ".restauration")
            provisoire.write_bytes(archive.read(REGLAGES))
            os.replace(provisoire, perso)
            config.recharger_si_modifie(forcer=True)

        releves = _releves(archive)
        if releves:
            depot = configuration.dossier_imports(chemin_db)
            depot.mkdir(parents=True, exist_ok=True)
            for nom, fichier in releves:
                (depot / fichier).write_bytes(archive.read(nom))

    # Le classifieur n'est pas sauvegarde : il se reentraine sur ces operations.
    try:
        from . import apprentissage
        apprentissage.reentrainer(conn, config)
    except Exception:  # noqa: BLE001 -- facultatif, les regles suffisent
        pass
    contenu = Contenu(str(manifeste.get("date") or "")[:10], operations, regles, derniere,
                      reglages, len(releves))
    return contenu, avertissements
