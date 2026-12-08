"""Fonctionnement sans fenetre : service au demarrage de session, ouverture, arret.

Sans console, trois problemes a regler :

* ou vont les messages ?        -> un journal tournant dans data/logs/
* comment ouvrir l'interface ?  -> `ouvrir` demarre le service si besoin
* comment arreter ?             -> `arreter` termine le processus qui ecoute
                                   sur le port, APRES avoir verifie que c'est
                                   bien BudgetBot et pas un autre programme.

Aucune elevation de droits : tout se passe dans la session de l'utilisateur.
Windows, macOS et Linux, avec ce que chaque systeme fournit d'origine :
PowerShell ; ps et lsof sous macOS ; /proc sous Linux.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import systeme
from .configuration import DOSSIER_DATA, RACINE

DOSSIER_JOURNAUX = DOSSIER_DATA / "logs"
JOURNAL = DOSSIER_JOURNAUX / "budgetbot.log"

_SANS_FENETRE = 0x08000000        # CREATE_NO_WINDOW
_DETACHE = 0x00000008             # DETACHED_PROCESS
_NOUVEAU_GROUPE = 0x00000200      # CREATE_NEW_PROCESS_GROUP
_DRAPEAUX = {"creationflags": _SANS_FENETRE} if systeme.WINDOWS else {}


def pythonw() -> Path:
    """Interpreteur sans console du meme environnement (.venv ou python\\)."""
    return systeme.python_sans_console()


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------
class _VersJournal:
    """Remplace stdout/stderr : sous pythonw, ils n'existent pas."""

    def __init__(self, journal: logging.Logger, niveau: int):
        self._journal, self._niveau, self._tampon = journal, niveau, ""

    def write(self, texte: str) -> int:
        self._tampon += texte
        while "\n" in self._tampon:
            ligne, self._tampon = self._tampon.split("\n", 1)
            if ligne.strip():
                self._journal.log(self._niveau, ligne.rstrip())
        return len(texte)

    def flush(self) -> None:
        if self._tampon.strip():
            self._journal.log(self._niveau, self._tampon.rstrip())
        self._tampon = ""

    def isatty(self) -> bool:
        return False


def configurer_journal(chemin: Path = JOURNAL) -> Path:
    """Journal tournant (1 Mo x 3) : jamais de fichier qui grossit sans fin.

    Il contient les adresses consultees (ex. /rapport/2026-09) et les erreurs,
    jamais de libelle ni de montant : BudgetBot ne les ecrit pas dans ses logs.
    """
    chemin.parent.mkdir(parents=True, exist_ok=True)
    gestionnaire = RotatingFileHandler(chemin, maxBytes=1_000_000, backupCount=3,
                                       encoding="utf-8")
    gestionnaire.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s",
                                                "%Y-%m-%d %H:%M:%S"))
    racine = logging.getLogger()
    racine.handlers[:] = [gestionnaire]
    racine.setLevel(logging.INFO)

    sys.stdout = _VersJournal(logging.getLogger("budgetbot"), logging.INFO)
    sys.stderr = _VersJournal(logging.getLogger("budgetbot.erreurs"), logging.ERROR)
    return chemin


# ---------------------------------------------------------------------------
# Processus
# ---------------------------------------------------------------------------
def _commande(arguments: list[str]) -> str:
    """Sortie d'une commande du systeme, vide si elle echoue ou n'existe pas."""
    try:
        resultat = subprocess.run(arguments, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=30, **_DRAPEAUX)
    except (OSError, subprocess.SubprocessError):
        return ""
    return resultat.stdout.strip()


def _powershell(commande: str) -> str:
    return _commande(["powershell", "-NoProfile", "-NonInteractive", "-Command", commande])


def _pid_proc(port: int) -> int | None:
    """Linux : socket en ecoute (/proc/net/tcp*) puis processus qui la detient.
    Seuls les processus de l'utilisateur sont lisibles : c'est le cas de BudgetBot."""
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lignes = Path(table).read_text(encoding="ascii").splitlines()[1:]
        except OSError:
            continue
        for ligne in lignes:
            champs = ligne.split()
            if (len(champs) > 9 and champs[3] == "0A"                     # LISTEN
                    and int(champs[1].rsplit(":", 1)[1], 16) == int(port)):
                inodes.add(f"socket:[{champs[9]}]")
    if not inodes:
        return None
    for dossier in Path("/proc").iterdir():
        if not dossier.name.isdigit():
            continue
        try:
            for descripteur in (dossier / "fd").iterdir():
                try:
                    if os.readlink(descripteur) in inodes:
                        return int(dossier.name)
                except OSError:
                    continue
        except OSError:
            continue
    return None


def pid_ecoutant(port: int) -> int | None:
    """PID du processus qui ecoute sur ce port local, s'il y en a un."""
    if systeme.WINDOWS:
        # Pas de « -State Listen » : selon les versions de Windows (build 26300), un
        # socket en ecoute est annonce FIN_WAIT_1 ou avec un etat illisible. Ce qui ne
        # trompe pas : il n'a pas de port distant, contrairement a une connexion.
        sortie = _powershell(
            f"(Get-NetTCPConnection -LocalPort {int(port)} -ErrorAction SilentlyContinue "
            f"| Where-Object {{ $_.RemotePort -eq 0 }} | Select-Object -First 1).OwningProcess")
        return int(sortie) if sortie.isdigit() else None
    if systeme.LINUX:
        pid = _pid_proc(port)
        if pid:
            return pid
    if shutil.which("lsof"):
        sortie = _commande(["lsof", "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"])
        premier = sortie.split()[0] if sortie else ""
        return int(premier) if premier.isdigit() else None
    return None


def ligne_de_commande(pid: int) -> str:
    if systeme.WINDOWS:
        return _powershell(
            f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine")
    try:
        return Path(f"/proc/{int(pid)}/cmdline").read_bytes().replace(
            b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return _commande(["ps", "-p", str(int(pid)), "-o", "command="])


def pid_parent(pid: int) -> int | None:
    if systeme.WINDOWS:
        sortie = _powershell(
            f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').ParentProcessId")
    else:
        sortie = _commande(["ps", "-p", str(int(pid)), "-o", "ppid="])
    sortie = sortie.strip()
    return int(sortie) if sortie.isdigit() and int(sortie) > 1 else None


def _vivant(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def terminer(pid: int) -> None:
    """Termine le processus : taskkill sous Windows ; ailleurs SIGTERM, puis
    SIGKILL s'il est encore la cinq secondes plus tard."""
    if systeme.WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                       creationflags=_SANS_FENETRE)
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    if not attendre(lambda: not _vivant(pid), delai=5, pas=0.2):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def est_budgetbot(pid: int) -> bool:
    """Garde-fou avant d'arreter quoi que ce soit.

    On exige "-m budgetbot" et non le simple mot "budgetbot" : le dossier du
    projet s'appelle BudgetBot, n'importe quel programme lance depuis la
    passerait sinon le controle.
    """
    return "-m budgetbot" in " ".join(ligne_de_commande(pid).lower().split())


def demarrer_detache(options: list[str] | None = None) -> None:
    """Lance `budgetbot service` sans fenetre, independant du processus appelant."""
    # -s : pas de site-packages utilisateur de la machine (voir creer_raccourcis).
    commande = [str(pythonw()), "-s", "-m", "budgetbot", *(options or []), "service"]
    detache = ({"creationflags": _SANS_FENETRE | _DETACHE | _NOUVEAU_GROUPE}
               if systeme.WINDOWS else {"start_new_session": True})
    subprocess.Popen(
        commande, cwd=str(RACINE), close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        **detache)


def attendre(condition, delai: float = 25.0, pas: float = 0.4) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(pas)
    return condition()


def _port_repond(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prise:
        prise.settimeout(0.5)
        return prise.connect_ex(("127.0.0.1", int(port))) == 0


def arreter(port: int) -> tuple[bool, str]:
    """Arrete BudgetBot. Retourne (succes, message)."""
    pid = pid_ecoutant(port)
    if pid is None:
        if _port_repond(port):
            return False, (f"Le port {port} répond, mais impossible de savoir quel programme "
                           f"l'occupe. Rien n'a été arrêté.")
        return True, "BudgetBot n'était pas lancé."
    if not est_budgetbot(pid):
        return False, (f"Le port {port} est occupé par un autre programme "
                       f"(processus {pid}). Rien n'a été arrêté.")
    terminer(pid)
    if attendre(lambda: pid_ecoutant(port) is None, delai=10):
        return True, "BudgetBot est arrêté."
    return False, f"BudgetBot (processus {pid}) ne s'est pas arrêté."


def _applescript(texte: str) -> str:
    """Chaine AppleScript entre guillemets."""
    return '"' + texte.replace("\\", "\\\\").replace('"', '\\"') + '"'


def boite_message(titre: str, texte: str, erreur: bool = False) -> None:
    """Retour visuel quand il n'y a pas de console (raccourci, demarrage)."""
    if systeme.WINDOWS:
        import ctypes
        icone = 0x10 if erreur else 0x40        # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, texte, titre,
                                         icone | 0x10000)  # MB_SETFOREGROUND
        return
    if systeme.MACOS:
        _commande(["osascript", "-e",
                   f"display dialog {_applescript(texte)} with title {_applescript(titre)} "
                   f'buttons {{"OK"}} default button 1 with icon '
                   + ("stop" if erreur else "note")])
        return
    if shutil.which("zenity"):
        _commande(["zenity", "--error" if erreur else "--info", "--no-wrap",
                   f"--title={titre}", f"--text={texte}"])
    elif shutil.which("kdialog"):
        _commande(["kdialog", "--title", titre, "--error" if erreur else "--msgbox", texte])
    elif shutil.which("notify-send"):
        _commande(["notify-send", titre, texte])
    else:
        print(f"{titre} : {texte}", file=sys.__stderr__ or sys.stderr)
