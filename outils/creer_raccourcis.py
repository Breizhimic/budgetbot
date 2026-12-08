r"""Cree l'icone et les raccourcis de BudgetBot (Windows, macOS, Linux).

    python outils/creer_raccourcis.py
    python outils/creer_raccourcis.py --demarrage
    python outils/creer_raccourcis.py --retirer-demarrage
    python outils/creer_raccourcis.py --bureau
    python outils/creer_raccourcis.py --profil marie --demarrage

Toujours : dossier Raccourcis/ du projet
  - BudgetBot           ouvre l'interface (demarre le service si besoin)
  - Arrêter BudgetBot   arrete le service
  Windows : raccourcis .lnk ; macOS : petites applications .app ; Linux :
  fichiers .desktop, aussi ajoutes au menu des applications.

--bureau : Windows, raccourci sur le Bureau ; macOS, application dans
~/Applications (Launchpad, Spotlight) ; Linux, menu des applications et
icone sur le Bureau s'il existe.

--demarrage : BudgetBot se lance seul, sans fenetre, a chaque ouverture de
session. Aucun droit administrateur, rien d'installe hors de ta session :
Windows, dossier Demarrage ; macOS, LaunchAgent (~/Library/LaunchAgents) ;
Linux, ~/.config/autostart (norme XDG).

--profil <cle> : meme chose pour le profil d'une autre personne. Les raccourcis
portent son nom et chaque profil a sa propre entree de demarrage : activer ou
retirer l'une ne touche jamais les autres.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from budgetbot import systeme  # noqa: E402

# Le raccourci vise le Python qui a les bibliotheques : paquet Windows
# (python\), environnement cree par l'installateur ou de developpement (.venv).
PYTHON = systeme.python_projet(RACINE)
PYTHONW = systeme.python_sans_console(PYTHON) if PYTHON else None
# -s : ignorer les bibliotheques installees « pour l'utilisateur » sur la
# machine, qui passeraient sinon devant celles de BudgetBot.
OPTIONS_PYTHON = "-s "
DOSSIER_RACCOURCIS = RACINE / "Raccourcis"
ICONE = DOSSIER_RACCOURCIS / "budgetbot.ico"
NOM_DEMARRAGE = "BudgetBot.lnk"
MARQUE_RACINE = "# racine: "          # relu par mise_a_jour.py (application macOS)


def _noms(profil) -> tuple[str, str, str, list[str], str]:
    """(nom ouvrir, nom arreter, entree demarrage Windows, options CLI, cle).

    Le profil principal garde exactement ses anciens noms : une entree de
    demarrage deja en place ne doit pas se retrouver en double.
    """
    if profil is None or profil.principal:
        return "BudgetBot", "Arrêter BudgetBot", NOM_DEMARRAGE, [], ""
    suffixe = profil.nom.replace("/", "-").replace("\\", "-")
    return (f"BudgetBot - {suffixe}", f"Arrêter BudgetBot - {suffixe}",
            f"BudgetBot - {profil.cle}.lnk", ["--profil", profil.cle], profil.cle)


def creer_icone(chemin: Path) -> Path:
    """Icone du raccourci : meme dessin que l'application (budgetbot/icone.py)."""
    from budgetbot import icone

    chemin.parent.mkdir(parents=True, exist_ok=True)
    if chemin.suffix == ".icns":
        icone.icns(chemin)
    elif chemin.suffix == ".png":
        icone.fichier_png(chemin)
    else:
        icone.ico(chemin)
    return chemin


# ---------------------------------------------------------------------------
# Windows : raccourcis .lnk
# ---------------------------------------------------------------------------
def _ps(texte: str) -> str:
    """Chaine PowerShell entre apostrophes : on double les apostrophes internes."""
    return "'" + str(texte).replace("'", "''") + "'"


def _powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8")


def creer_raccourci(destination: Path, cible: Path, arguments: str,
                    icone: Path, description: str) -> None:
    """Cree un .lnk via WScript.Shell (present sur tout Windows, sans pywin32)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        f"{_ps(destination)}); "
        f"$s.TargetPath = {_ps(cible)}; "
        f"$s.Arguments = {_ps(arguments)}; "
        f"$s.WorkingDirectory = {_ps(RACINE)}; "
        f"$s.IconLocation = {_ps(icone)}; "
        f"$s.Description = {_ps(description)}; "
        "$s.Save()")
    resultat = _powershell(script)
    if resultat.returncode != 0 or not destination.exists():
        raise RuntimeError(
            f"Creation du raccourci impossible ({destination}) :\n{resultat.stderr.strip()}")


def dossier_special(nom: str) -> Path:
    """Bureau ou Demarrage, y compris quand ils sont rediriges (OneDrive)."""
    resultat = _powershell(f"[Environment]::GetFolderPath('{nom}')")
    chemin = resultat.stdout.strip()
    if resultat.returncode != 0 or not chemin:
        raise RuntimeError(f"Dossier Windows '{nom}' introuvable.")
    return Path(chemin)


def _windows(args, noms, etiquette) -> Path | None:
    nom_ouvrir, nom_arret, nom_demarrage, options, _ = noms
    texte_options = "".join(f"{o} " for o in options)
    creer_icone(ICONE)
    print(f"  icone      : {ICONE}")

    ouvrir = DOSSIER_RACCOURCIS / f"{nom_ouvrir}.lnk"
    creer_raccourci(ouvrir, PYTHONW, f"{OPTIONS_PYTHON}-m budgetbot {texte_options}ouvrir",
                    ICONE, f"Ouvrir BudgetBot{etiquette} (le demarre si besoin)")
    print(f"  raccourci  : {ouvrir}")

    arret = DOSSIER_RACCOURCIS / f"{nom_arret}.lnk"
    creer_raccourci(arret, PYTHONW, f"{OPTIONS_PYTHON}-m budgetbot {texte_options}arreter",
                    ICONE, f"Arreter BudgetBot{etiquette}")
    print(f"  raccourci  : {arret}")

    if args.bureau:
        sur_bureau = dossier_special("Desktop") / f"{nom_ouvrir}.lnk"
        creer_raccourci(sur_bureau, PYTHONW,
                        f"{OPTIONS_PYTHON}-m budgetbot {texte_options}ouvrir", ICONE,
                        f"Ouvrir BudgetBot{etiquette} (le demarre si besoin)")
        print(f"  raccourci  : {sur_bureau}")

    demarrage = dossier_special("Startup") / nom_demarrage
    if args.retirer_demarrage:
        if demarrage.exists():
            demarrage.unlink()
            print(f"  retire     : {demarrage}")
    elif args.demarrage:
        creer_raccourci(demarrage, PYTHONW,
                        f"{OPTIONS_PYTHON}-m budgetbot {texte_options}service", ICONE,
                        f"BudgetBot{etiquette} en arriere-plan (sans fenetre)")
        print(f"  demarrage  : {demarrage}")
    return demarrage if demarrage.exists() else None


# ---------------------------------------------------------------------------
# macOS : applications .app et LaunchAgent
# ---------------------------------------------------------------------------
def creer_app_mac(destination: Path, nom: str, arguments: list[str], icone: Path,
                  identifiant: str) -> Path:
    """Application minimale : un script bash qui lance BudgetBot, sans Terminal.

    Creee sur place (jamais telechargee) : Gatekeeper ne la bloque pas.
    """
    if destination.exists():
        shutil.rmtree(destination)
    contenu = destination / "Contents"
    (contenu / "MacOS").mkdir(parents=True)
    (contenu / "Resources").mkdir()
    script = contenu / "MacOS" / "budgetbot"
    script.write_text(
        "#!/bin/bash\n"
        f"{MARQUE_RACINE}{RACINE}\n"
        f"# {nom} -- cree par l'installation de BudgetBot ; si le dossier BudgetBot\n"
        "# est deplace, relancer l'installation recree cette application.\n"
        f"cd {shlex.quote(str(RACINE))} || exit 1\n"
        f"export {systeme.VARIABLE_SANS_CONSOLE}=1 PYTHONUTF8=1\n"
        f"exec {shlex.quote(str(PYTHON))} -s -m budgetbot "
        + " ".join(shlex.quote(a) for a in arguments) + "\n",
        encoding="utf-8")
    script.chmod(0o755)
    shutil.copy2(icone, contenu / "Resources" / "budgetbot.icns")
    with open(contenu / "Info.plist", "wb") as f:
        plistlib.dump({
            "CFBundleName": nom, "CFBundleDisplayName": nom,
            "CFBundleIdentifier": identifiant, "CFBundleExecutable": "budgetbot",
            "CFBundleIconFile": "budgetbot", "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
            "LSUIElement": True,          # pas d'icone qui sautille dans le Dock
        }, f)
    return destination


def agent_mac(chemin: Path, etiquette: str, arguments: list[str]) -> Path:
    """LaunchAgent : `budgetbot service` a chaque ouverture de session."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "wb") as f:
        plistlib.dump({
            "Label": etiquette,
            "ProgramArguments": [str(PYTHON), "-s", "-m", "budgetbot", *arguments, "service"],
            "WorkingDirectory": str(RACINE),
            "RunAtLoad": True,
            "EnvironmentVariables": {systeme.VARIABLE_SANS_CONSOLE: "1", "PYTHONUTF8": "1"},
            "StandardOutPath": "/dev/null", "StandardErrorPath": "/dev/null",
        }, f)
    return chemin


def _macos(args, noms, etiquette) -> Path | None:
    nom_ouvrir, nom_arret, _, options, cle = noms
    icone = creer_icone(DOSSIER_RACCOURCIS / "budgetbot.icns")
    base = systeme.ETIQUETTE_AGENT + (f".{cle}" if cle else "")
    ouvrir = creer_app_mac(DOSSIER_RACCOURCIS / f"{nom_ouvrir}.app", nom_ouvrir,
                           options + ["ouvrir"], icone, f"{base}.ouvrir")
    print(f"  application : {ouvrir}")
    arret = creer_app_mac(DOSSIER_RACCOURCIS / f"{nom_arret}.app", nom_arret,
                          options + ["arreter"], icone, f"{base}.arreter")
    print(f"  application : {arret}")
    if args.bureau:
        dans_applications = creer_app_mac(
            systeme.dossier_applications_mac() / f"{nom_ouvrir}.app", nom_ouvrir,
            options + ["ouvrir"], icone, f"{base}.ouvrir")
        print(f"  application : {dans_applications}")

    demarrage = systeme.dossier_agents_mac() / f"{base}.service.plist"
    if args.retirer_demarrage:
        if demarrage.exists():
            demarrage.unlink()
            print(f"  retire     : {demarrage}")
    elif args.demarrage:
        agent_mac(demarrage, f"{base}.service", options)
        print(f"  demarrage  : {demarrage}")
    return demarrage if demarrage.exists() else None


# ---------------------------------------------------------------------------
# Linux : fichiers .desktop (menu, Bureau, autostart XDG)
# ---------------------------------------------------------------------------
_A_PROTEGER = set(' \t\n"\'\\><~|&;$*?#()`')


def _argument_desktop(argument: str) -> str:
    """Argument de la cle Exec, selon la norme Desktop Entry : entre guillemets
    s'il contient un caractere reserve ; % double ; barre oblique inverse doublee
    deux fois (echappement de chaine, puis de guillemets)."""
    argument = argument.replace("%", "%%")
    if not set(argument) & _A_PROTEGER:
        return argument
    for caractere, remplacement in (("\\", "\\\\\\\\"), ('"', '\\\\"'), ("`", "\\\\`"),
                                    ("$", "\\\\$")):
        argument = argument.replace(caractere, remplacement)
    return f'"{argument}"'


def entree_desktop(chemin: Path, nom: str, commentaire: str, arguments: list[str],
                   icone: Path, autostart: bool = False) -> Path:
    commande = ["env", f"{systeme.VARIABLE_SANS_CONSOLE}=1", "PYTHONUTF8=1",
                str(PYTHON), "-s", "-m", "budgetbot", *arguments]
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={nom}\n"
        f"Comment={commentaire}\n"
        f"Exec={' '.join(_argument_desktop(a) for a in commande)}\n"
        f"Path={str(RACINE).replace(chr(92), chr(92) * 2)}\n"
        f"Icon={icone}\n"
        "Terminal=false\n"
        "Categories=Office;Finance;\n"
        + ("X-GNOME-Autostart-enabled=true\n" if autostart else ""),
        encoding="utf-8")
    chemin.chmod(0o755)
    return chemin


def _bureau_linux() -> Path | None:
    try:
        sortie = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True,
                                text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        sortie = ""
    bureau = Path(sortie) if sortie else Path.home() / "Desktop"
    return bureau if bureau.is_dir() and bureau != Path.home() else None


def _linux(args, noms, etiquette) -> Path | None:
    nom_ouvrir, nom_arret, _, options, cle = noms
    icone = creer_icone(DOSSIER_RACCOURCIS / "budgetbot.png")
    fichier = "budgetbot" + (f"-{cle}" if cle else "")
    for dossier in (DOSSIER_RACCOURCIS, systeme.dossier_menu_linux()):
        ouvrir = entree_desktop(dossier / f"{fichier}.desktop", nom_ouvrir,
                                f"Ouvrir BudgetBot{etiquette}", options + ["ouvrir"], icone)
        arret = entree_desktop(dossier / f"{fichier}-arreter.desktop", nom_arret,
                               f"Arrêter BudgetBot{etiquette}", options + ["arreter"], icone)
        print(f"  raccourcis : {ouvrir.parent}")
    if args.bureau:
        bureau = _bureau_linux()
        if bureau:
            sur_bureau = entree_desktop(bureau / f"{fichier}.desktop", nom_ouvrir,
                                        f"Ouvrir BudgetBot{etiquette}", options + ["ouvrir"],
                                        icone)
            # GNOME n'ouvre une icone du Bureau qu'une fois marquee « de confiance ».
            if shutil.which("gio"):
                subprocess.run(["gio", "set", str(sur_bureau), "metadata::trusted", "true"],
                               capture_output=True)
            print(f"  raccourci  : {sur_bureau}")

    demarrage = systeme.dossier_autostart_linux() / f"{fichier}.desktop"
    if args.retirer_demarrage:
        if demarrage.exists():
            demarrage.unlink()
            print(f"  retire     : {demarrage}")
    elif args.demarrage:
        entree_desktop(demarrage, nom_ouvrir, f"BudgetBot{etiquette} en arrière-plan",
                       options + ["service"], icone, autostart=True)
        print(f"  demarrage  : {demarrage}")
    return demarrage if demarrage.exists() else None


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(
        description="Cree l'icone et les raccourcis de BudgetBot.")
    analyseur.add_argument("--bureau", action="store_true",
                           help="raccourci supplementaire : Bureau (Windows), "
                                "Applications (macOS), menu et Bureau (Linux)")
    analyseur.add_argument("--demarrage", action="store_true",
                           help="lancer BudgetBot sans fenetre a l'ouverture de session")
    analyseur.add_argument("--retirer-demarrage", action="store_true",
                           help="ne plus lancer BudgetBot a l'ouverture de session")
    analyseur.add_argument("--profil", metavar="CLE",
                           help="raccourcis du profil d'une autre personne")
    args = analyseur.parse_args(argv)

    if PYTHON is None or not PYTHONW.exists():
        print(f"  Environnement Python introuvable dans {RACINE} : lance d'abord "
              f"l'installation.")
        return 1

    from budgetbot import profils as mod_profils

    try:
        profil = mod_profils.trouver(args.profil) if args.profil else None
    except mod_profils.ErreurProfil as exc:
        print(f"  {exc}")
        return 1
    noms = _noms(profil)
    etiquette = f" ({profil.nom})" if profil and not profil.principal else ""

    if systeme.WINDOWS:
        demarrage = _windows(args, noms, etiquette)
    elif systeme.MACOS:
        demarrage = _macos(args, noms, etiquette)
    else:
        demarrage = _linux(args, noms, etiquette)

    print()
    if demarrage:
        print(f"  Demarrage automatique{etiquette} : ACTIF "
              f"(sans fenetre, a chaque ouverture de session)")
    else:
        print(f"  Demarrage automatique{etiquette} : inactif "
              f"(--demarrage pour l'activer)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
