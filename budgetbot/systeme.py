"""Le systeme d'exploitation : Windows, macOS ou Linux.

Tout ce qui en depend passe par ici ou par arriere_plan.py (processus) et
outils/creer_raccourcis.py (raccourcis, demarrage automatique). Le reste de
BudgetBot est identique partout.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
NOM = "Windows" if WINDOWS else "macOS" if MACOS else "Linux"

# Pose par les raccourcis macOS / Linux (application, menu, demarrage) : pas de
# terminal pour lire les messages, il faut une boite de dialogue. Sous Windows,
# pythonw.exe le dit deja (sys.stdout vaut None).
VARIABLE_SANS_CONSOLE = "BUDGETBOT_SANS_CONSOLE"


def sans_console() -> bool:
    return sys.stdout is None or os.environ.get(VARIABLE_SANS_CONSOLE) == "1"


def service_en_ligne(dossier: Path | str) -> str | None:
    """Service en ligne qui synchronise ce dossier, reconnu a son chemin. Tes
    operations y partiraient, et la synchronisation peut abimer une base en cours
    d'ecriture. Sous Windows, OneDrive deplace souvent Documents et le Bureau."""
    chemin = str(dossier).lower()
    for motif, nom in (("onedrive", "OneDrive"), ("mobile documents", "iCloud"),
                       ("icloud", "iCloud"), ("dropbox", "Dropbox"),
                       ("google drive", "Google Drive"), ("googledrive", "Google Drive")):
        if motif in chemin:
            return nom
    return None


def python_projet(racine: Path) -> Path | None:
    """Python qui a les bibliotheques de BudgetBot dans ce dossier, s'il existe :
    paquet Windows (python\\), environnement cree par l'installateur ou de
    developpement (.venv)."""
    candidats = ((racine / ".venv" / "Scripts" / "python.exe", racine / "python" / "python.exe")
                 if WINDOWS else
                 (racine / ".venv" / "bin" / "python3", racine / ".venv" / "bin" / "python"))
    return next((c for c in candidats if c.exists()), None)


def python_sans_console(python: Path | None = None) -> Path:
    """Meme interpreteur, sans fenetre de console (pythonw.exe sous Windows)."""
    python = Path(python or sys.executable)
    if WINDOWS:
        candidat = python.with_name("pythonw.exe")
        if candidat.exists():
            return candidat
    return python


# ---------------------------------------------------------------------------
# Ou vivent les raccourcis de BudgetBot (crees par outils/creer_raccourcis.py,
# relus par mise_a_jour.py pour retrouver une ancienne installation).
# ---------------------------------------------------------------------------
ETIQUETTE_AGENT = "local.budgetbot"          # macOS : local.budgetbot[.cle].service


def dossier_applications_mac() -> Path:
    """~/Applications : visible dans le Launchpad et Spotlight, sans droits admin."""
    return Path.home() / "Applications"


def dossier_agents_mac() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def _xdg(variable: str, defaut: str) -> Path:
    valeur = os.environ.get(variable, "")
    return Path(valeur) if valeur and Path(valeur).is_absolute() else Path.home() / defaut


def dossier_menu_linux() -> Path:
    """Entrees du menu des applications (norme XDG, GNOME, KDE, Xfce...)."""
    return _xdg("XDG_DATA_HOME", ".local/share") / "applications"


def dossier_autostart_linux() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "autostart"
