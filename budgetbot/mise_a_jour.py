r"""Passage a une nouvelle version : recuperer l'ancienne installation.

Lance par l'installateur du NOUVEAU dossier (outils/installer.py) :

1. retrouver l'ancienne installation : raccourcis BudgetBot du Bureau et du
   dossier Demarrage, puis dossiers voisins (zip extrait « a cote ») ;
2. l'arreter si elle tourne -- seulement un processus lance depuis CE dossier ;
3. recuperer ce qui appartient a la personne : la base (operations, imports,
   regles apprises, corrections), le reste du dossier data (releves, bilans,
   modele), personnalisation.yaml (categories, budgets, seuils) et, dans
   config.yaml, l'acces depuis le telephone et les ports.

Les donnees de l'ancien dossier ne sont jamais modifiees : la personne le
supprime elle-meme apres avoir verifie. Une base qui contient deja des
operations n'est jamais ecrasee.
"""

from __future__ import annotations

import plistlib
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import arriere_plan, configuration, profils, stockage, systeme

NOM_RACCOURCI = "BudgetBot.lnk"
FICHIERS_BASE = ("budgetbot.db", "budgetbot.db-wal", "budgetbot.db-shm")


class ErreurMiseAJour(RuntimeError):
    """Recuperation impossible ; le message dit quoi faire, en clair."""


@dataclass
class Ancienne:
    dossier: Path
    operations: int
    derniere: str | None          # date de la derniere operation, AAAA-MM-JJ
    modifiee: float               # derniere modification de la base (tri)

    def resume(self) -> str:
        texte = f"{self.operations} opération(s)"
        if self.derniere and len(self.derniere) >= 10:
            texte += (f", la dernière le {self.derniere[8:10]}/{self.derniere[5:7]}/"
                      f"{self.derniere[:4]}")
        return texte


@dataclass
class Bilan:
    operations: int
    regles: int
    reglages: bool                # personnalisation.yaml repris
    acces_mobile: bool            # acces depuis le telephone repris
    avertissements: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Retrouver l'ancienne installation
# ---------------------------------------------------------------------------
def _powershell(script: str) -> str:
    try:
        resultat = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    return resultat.stdout


def racine_de(chemin: Path) -> Path | None:
    """Dossier d'installation qui contient ce chemin (Python embarque, .venv...)."""
    for dossier in (chemin, *list(chemin.parents)[:4]):
        if (dossier / "budgetbot" / "__init__.py").is_file():
            return dossier.resolve()
    return None


def _cle_desktop(fichier: Path, cle: str) -> str | None:
    try:
        for ligne in fichier.read_text(encoding="utf-8", errors="replace").splitlines():
            if ligne.startswith(f"{cle}="):
                return ligne[len(cle) + 1:].strip().replace("\\\\", "\\")
    except OSError:
        pass
    return None


def _raccourcis_posix() -> dict[str, Path]:
    """macOS : application de ~/Applications et LaunchAgent ; Linux : menu des
    applications et autostart. Memes cles que sous Windows."""
    trouves: dict[str, Path] = {}
    if systeme.MACOS:
        script = systeme.dossier_applications_mac() / "BudgetBot.app" / "Contents" / "MacOS" / "budgetbot"
        try:
            for ligne in script.read_text(encoding="utf-8", errors="replace").splitlines():
                if ligne.startswith("# racine: "):
                    trouves["Desktop"] = racine_de(Path(ligne[len("# racine: "):].strip()))
        except OSError:
            pass
        agent = systeme.dossier_agents_mac() / f"{systeme.ETIQUETTE_AGENT}.service.plist"
        try:
            with open(agent, "rb") as f:
                trouves["Startup"] = racine_de(Path(plistlib.load(f).get("WorkingDirectory", "")))
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    else:
        for nom, fichier in (("Desktop", systeme.dossier_menu_linux() / "budgetbot.desktop"),
                             ("Startup", systeme.dossier_autostart_linux() / "budgetbot.desktop")):
            dossier = _cle_desktop(fichier, "Path")
            if dossier:
                trouves[nom] = racine_de(Path(dossier))
    return {nom: racine for nom, racine in trouves.items() if racine}


def lire_raccourcis() -> dict[str, Path]:
    """Installation visee par les raccourcis BudgetBot du Bureau et du Demarrage :
    {'Desktop': dossier, 'Startup': dossier}, sans les raccourcis absents."""
    if not systeme.WINDOWS:
        return _raccourcis_posix()
    sortie = _powershell(
        "$s = New-Object -ComObject WScript.Shell; "
        "foreach ($n in 'Desktop', 'Startup') { "
        f"$p = Join-Path ([Environment]::GetFolderPath($n)) '{NOM_RACCOURCI}'; "
        "if (Test-Path -LiteralPath $p) { $l = $s.CreateShortcut($p); "
        "$n + '|' + $l.WorkingDirectory + '|' + $l.TargetPath } }")
    trouves = {}
    for ligne in sortie.splitlines():
        nom, _, reste = ligne.strip().partition("|")
        dossier, _, cible = reste.partition("|")
        racine = ((racine_de(Path(dossier)) if dossier else None)
                  or (racine_de(Path(cible)) if cible else None))
        if nom and racine:
            trouves[nom] = racine
    return trouves


def nb_operations(base: Path) -> int:
    if not base.is_file():
        return 0
    try:
        conn = sqlite3.connect(base)
        try:
            return int(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def installation(dossier: Path) -> Ancienne | None:
    """L'installation de ce dossier, si elle contient des operations."""
    base = dossier / "data" / "budgetbot.db"
    if not (dossier / "budgetbot" / "__init__.py").is_file() or not base.is_file():
        return None
    try:
        conn = sqlite3.connect(base)
        try:
            n, derniere = conn.execute(
                "SELECT COUNT(*), MAX(date_op) FROM transactions").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    if not n:
        return None
    return Ancienne(dossier.resolve(), int(n), derniere, base.stat().st_mtime)


def candidats(nouveau: Path, raccourcis: dict[str, Path] | None = None) -> list[Ancienne]:
    """Anciennes installations avec des operations, la plus recemment utilisee
    d'abord. `raccourcis` : resultat de lire_raccourcis() (lu si absent)."""
    nouveau = nouveau.resolve()
    if raccourcis is None:
        raccourcis = lire_raccourcis()
    pistes = list(raccourcis.values())
    # Zip extrait a cote : ...\BudgetBot-2026-10-04\BudgetBot et
    # ...\BudgetBot-2026-10-06\BudgetBot ont le meme grand-parent.
    base = nouveau.parent.parent
    for motif in ("budgetbot/__init__.py", "*/budgetbot/__init__.py",
                  "*/*/budgetbot/__init__.py"):
        try:
            pistes += [p.parent.parent for p in base.glob(motif)]
        except OSError:
            continue
    vus, trouvees = {nouveau}, []
    for piste in pistes:
        dossier = piste.resolve()
        if dossier in vus:
            continue
        vus.add(dossier)
        ancienne = installation(dossier)
        if ancienne:
            trouvees.append(ancienne)
    return sorted(trouvees, key=lambda a: -a.modifiee)


# ---------------------------------------------------------------------------
# Arreter une installation
# ---------------------------------------------------------------------------
def _config_brute(dossier: Path) -> dict:
    try:
        with open(dossier / "config" / "config.yaml", encoding="utf-8") as f:
            brut = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return brut if isinstance(brut, dict) else {}


def _ports(brut: dict) -> tuple[int, int]:
    def entier(section: str, defaut: int) -> int:
        try:
            return int((brut.get(section) or {}).get("port", defaut))
        except (TypeError, ValueError):
            return defaut
    return entier("web", profils.PORT_WEB_PRINCIPAL), entier("acces_distant",
                                                             profils.PORT_DISTANT_PRINCIPAL)


def vient_de(lignes_de_commande: str, dossier: Path, posix: bool | None = None) -> bool:
    """Ces lignes de commande designent-elles un Python de ce dossier ?
    Separateur final compris : « ...\\BudgetBot » ne doit pas reconnaitre
    « ...\\BudgetBot-2026-10-06\\BudgetBot ». Casse ignoree, sauf sous Linux."""
    posix = (not systeme.WINDOWS) if posix is None else posix
    cle = str(dossier).rstrip("\\/") + ("/" if posix else "\\")
    if posix and systeme.LINUX:
        return cle in lignes_de_commande
    return cle.lower() in lignes_de_commande.lower()


def _lance_depuis(pid: int, dossier: Path) -> bool:
    """Le processus -- ou son parent, lanceur d'un .venv sous Windows -- vient
    de ce dossier."""
    lignes = arriere_plan.ligne_de_commande(pid)
    parent = arriere_plan.pid_parent(pid)
    if parent:
        lignes += "\n" + arriere_plan.ligne_de_commande(parent)
    return vient_de(lignes, dossier)


def arreter(dossier: Path) -> None:
    """Arrete BudgetBot s'il tourne depuis ce dossier. Une autre installation
    (autre dossier) n'est jamais touchee."""
    for port in dict.fromkeys(_ports(_config_brute(dossier))):
        pid = arriere_plan.pid_ecoutant(port)
        if not pid or not arriere_plan.est_budgetbot(pid) or not _lance_depuis(pid, dossier):
            continue
        arriere_plan.terminer(pid)
        if not arriere_plan.attendre(lambda: arriere_plan.pid_ecoutant(port) is None,
                                     delai=15):
            raise ErreurMiseAJour(
                f"L'ancienne version de BudgetBot ne s'arrête pas. Arrête-la (dossier "
                f"« Raccourcis » de {dossier}, puis « Arrêter BudgetBot »), puis relance "
                f"l'installation.")


# ---------------------------------------------------------------------------
# Recuperer
# ---------------------------------------------------------------------------
def recuperer(ancien: Path, nouveau: Path, arreter_instances: bool = True) -> Bilan:
    """Copie dans `nouveau` tout ce qui appartient a la personne dans `ancien`."""
    ancien, nouveau = ancien.resolve(), nouveau.resolve()
    source = installation(ancien)
    if ancien == nouveau or source is None:
        raise ErreurMiseAJour(f"Aucune opération à récupérer dans {ancien}.")
    data = nouveau / "data"
    base = data / "budgetbot.db"
    if nb_operations(base):
        raise ErreurMiseAJour(
            "Cette nouvelle version contient déjà des opérations : rien n'a été copié, "
            "pour ne rien écraser.")
    if arreter_instances:
        arreter(ancien)
        arreter(nouveau)

    dossier_config = nouveau / "config"
    chemin_config = dossier_config / "config.yaml"
    chemin_perso = dossier_config / configuration.NOM_PERSONNALISATION
    texte_config = chemin_config.read_text(encoding="utf-8")
    perso_existait = chemin_perso.exists()
    avertissements: list[str] = []
    try:
        # 1. La base : copie coherente (API de sauvegarde de SQLite), y compris
        #    ce qui n'etait encore que dans le journal -wal.
        data.mkdir(parents=True, exist_ok=True)
        for nom in FICHIERS_BASE:
            (data / nom).unlink(missing_ok=True)
        lecture = sqlite3.connect(ancien / "data" / "budgetbot.db")
        try:
            ecriture = sqlite3.connect(base)
            try:
                lecture.backup(ecriture)
            finally:
                ecriture.close()
        finally:
            lecture.close()
        # 2. Le reste : releves, bilans, modele, journaux ; profils d'autres personnes.
        shutil.copytree(ancien / "data", data, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(*FICHIERS_BASE, "LISEZ-MOI.txt",
                                                      ".essai_ecriture"))
        if (ancien / "profils").is_dir():
            shutil.copytree(ancien / "profils", nouveau / "profils", dirs_exist_ok=True)

        # 3. Reglages de l'interface, puis acces depuis le telephone et ports
        #    (ecrits dans config.yaml par « Acces mobile »).
        reglages = (ancien / "config" / configuration.NOM_PERSONNALISATION).is_file()
        if reglages:
            shutil.copy2(ancien / "config" / configuration.NOM_PERSONNALISATION, chemin_perso)
        brut = _config_brute(ancien)
        acces = brut.get("acces_distant") if isinstance(brut.get("acces_distant"), dict) else {}
        utilisateurs = [str(u) for u in (acces.get("utilisateurs_autorises") or [])
                        if u and '"' not in str(u) and "\n" not in str(u)]
        acces_mobile = bool(acces.get("actif"))
        try:
            port_web, port_distant = _ports(brut)
            chemin_config.write_text(profils.adapter_config(
                texte_config, port_web, port_distant, utilisateurs, actif=acces_mobile),
                encoding="utf-8")
        except profils.ErreurProfil:
            acces_mobile = False
            avertissements.append(
                "L'accès depuis le téléphone n'a pas pu être repris : double-clique sur "
                "« Acces mobile » dans ce dossier.")

        # 4. La configuration obtenue doit se charger ; sinon, revenir aux
        #    reglages par defaut plutot que livrer un BudgetBot qui ne demarre pas :
        #    d'abord sans personnalisation.yaml, puis sans l'acces repris.
        regles_yaml = dossier_config / "rules.yaml"
        try:
            configuration.charger(chemin_config, regles_yaml, chemin_perso)
        except configuration.ErreurConfig as exc:
            if reglages:
                chemin_perso.replace(chemin_perso.with_name(
                    configuration.NOM_PERSONNALISATION + ".ancienne"))
                reglages = False
                avertissements.append(
                    f"Tes réglages n'ont pas pu être repris ({exc}). Tes opérations et "
                    f"tes règles, si : refais tes budgets dans l'onglet Réglages.")
            try:
                configuration.charger(chemin_config, regles_yaml, chemin_perso)
            except configuration.ErreurConfig:
                chemin_config.write_text(texte_config, encoding="utf-8")
                if acces_mobile:
                    acces_mobile = False
                    avertissements.append(
                        "L'accès depuis le téléphone n'a pas pu être repris : "
                        "double-clique sur « Acces mobile » dans ce dossier.")
                configuration.charger(chemin_config, regles_yaml, chemin_perso)

        # 5. Controle : la base copiee s'ouvre avec CETTE version et a tout.
        conn = stockage.connexion(base)
        try:
            operations = conn.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
            regles = conn.execute("SELECT COUNT(*) n FROM regles_apprises").fetchone()["n"]
        finally:
            conn.close()
        if operations != source.operations:
            raise ErreurMiseAJour(
                f"Copie incomplète ({operations} opérations sur {source.operations}).")
    except Exception:
        # Rien de partiel : la prochaine installation repart de zero. L'ancien
        # dossier, lui, n'a pas ete modifie.
        chemin_config.write_text(texte_config, encoding="utf-8")
        if not perso_existait:
            chemin_perso.unlink(missing_ok=True)
        for nom in FICHIERS_BASE:
            (data / nom).unlink(missing_ok=True)
        raise
    return Bilan(operations, regles, reglages, acces_mobile, avertissements)
