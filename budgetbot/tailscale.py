"""Tailscale, via sa ligne de commande.

Lecture (statut, publications) partout ; ecriture uniquement dans publier() et
retirer(), que seule l'activation de l'acces mobile appelle. Sans Tailscale
installe, chaque lecture renvoie un resultat vide au lieu d'echouer.

Rappel du modele : BudgetBot n'ecoute que sur 127.0.0.1. `tailscale serve`
publie un port local en HTTPS sur le tailnet -- jamais sur Internet (ce serait
`tailscale funnel`, que BudgetBot n'utilise pas).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_SANS_FENETRE = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def executable() -> str | None:
    """Chemin de la commande tailscale : PATH, puis emplacement par defaut."""
    trouve = shutil.which("tailscale")
    if trouve:
        return trouve
    if sys.platform == "win32":
        defaut = (Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                  / "Tailscale" / "tailscale.exe")
        if defaut.exists():
            return str(defaut)
    if sys.platform == "darwin":
        # Application Tailscale (site ou App Store) : son executable sert aussi
        # de ligne de commande. Homebrew, lui, est dans le PATH.
        defaut = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
        if defaut.exists():
            return str(defaut)
    return None


def executer(*arguments: str, delai: float = 30) -> subprocess.CompletedProcess | None:
    """Lance `tailscale <arguments>`. None si Tailscale est absent ou bloque."""
    commande = executable()
    if not commande:
        return None
    try:
        return subprocess.run([commande, *arguments], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=delai,
                              **_SANS_FENETRE)
    except (OSError, subprocess.SubprocessError):
        return None


def json_de(*arguments: str) -> dict:
    """Sortie JSON d'une commande tailscale, ou {} si indisponible."""
    resultat = executer(*arguments, "--json", delai=15)
    if resultat is None or resultat.returncode != 0:
        return {}
    try:
        contenu = json.loads(resultat.stdout or "{}")
    except ValueError:
        return {}
    return contenu if isinstance(contenu, dict) else {}


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
def statut() -> dict:
    return json_de("status")


def connecte(etat: dict) -> bool:
    return etat.get("BackendState") == "Running"


def identite(etat: dict) -> str | None:
    """Login de l'utilisateur proprietaire de cette machine (ex. marie@gmail.com).

    C'est la valeur que `tailscale serve` placera dans l'en-tete
    Tailscale-User-Login, et donc celle a autoriser dans acces_distant.
    """
    soi = etat.get("Self") or {}
    utilisateur = (etat.get("User") or {}).get(str(soi.get("UserID")), {})
    return str(utilisateur.get("LoginName") or "") or None


def nom_machine(etat: dict) -> str | None:
    """machine.tailnet.ts.net, sans le point final du DNS."""
    return str((etat.get("Self") or {}).get("DNSName") or "").rstrip(".") or None


def nom_tailnet(etat: dict) -> str | None:
    return str((etat.get("CurrentTailnet") or {}).get("Name") or "") or None


def https_actif(etat: dict) -> bool:
    """Certificats HTTPS disponibles (a activer une fois dans la console)."""
    return bool(etat.get("CertDomains"))


def adresse(machine: str, port_https: int) -> str:
    return f"https://{machine}/" if port_https == 443 else f"https://{machine}:{port_https}/"


def port_local(cible: str) -> int | None:
    """'http://127.0.0.1:8766' ou '127.0.0.1:8766' -> 8766."""
    correspondance = re.search(r"(?:127\.0\.0\.1|localhost|\[::1\]):(\d+)", cible or "")
    return int(correspondance.group(1)) if correspondance else None


def publications() -> list[tuple[int, int | None]]:
    """[(port HTTPS du tailnet, port local vise)] publies par `tailscale serve`."""
    etat = json_de("serve", "status")
    vues: dict[int, int | None] = {}
    for port, regle in (etat.get("TCP") or {}).items():
        if str(port).isdigit():
            cible = port_local(str((regle or {}).get("TCPForward") or "")) \
                if isinstance(regle, dict) else None
            vues.setdefault(int(port), cible)
    for hote, web in (etat.get("Web") or {}).items():
        port = str(hote).rsplit(":", 1)[-1]
        if not port.isdigit():
            continue
        for gestion in ((web or {}).get("Handlers") or {}).values():
            cible = port_local(str((gestion or {}).get("Proxy") or ""))
            if cible:
                vues[int(port)] = cible
        vues.setdefault(int(port), None)
    return sorted(vues.items())


def ports_publies() -> tuple[set[int], set[int]]:
    """(ports du tailnet deja publies, ports locaux vers lesquels ils renvoient).

    Les seconds appartiennent a d'autres services MEME quand ceux-ci sont
    arretes : un simple test d'ecoute ne les verrait pas.
    """
    publies = publications()
    return ({p for p, _ in publies}, {local for _, local in publies if local})


# ---------------------------------------------------------------------------
# Ecriture
# ---------------------------------------------------------------------------
def publier(port_https: int, port_cible: int) -> subprocess.CompletedProcess | None:
    """Publie 127.0.0.1:port_cible en HTTPS sur le tailnet (persiste au redemarrage)."""
    return executer("serve", "--bg", f"--https={port_https}",
                    f"http://127.0.0.1:{port_cible}", delai=90)


def retirer(port_https: int) -> subprocess.CompletedProcess | None:
    return executer("serve", f"--https={port_https}", "off", delai=60)
