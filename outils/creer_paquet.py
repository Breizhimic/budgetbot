r"""Paquets autonomes de BudgetBot, a donner a quelqu'un pour son propre ordinateur.

    .venv\Scripts\python.exe outils\creer_paquet.py
        -> dist\BudgetBot-Windows-AAAA-MM-JJ.zip   (Python fourni)
           dist\BudgetBot-macOS-AAAA-MM-JJ.zip
           dist\BudgetBot-Linux-AAAA-MM-JJ.tar.gz
           dist\README.pdf
    .venv\Scripts\python.exe outils\creer_paquet.py --cible linux

Contenu commun : le code, la configuration PAR DEFAUT, README.pdf.
Windows : plus un Python complet avec ses bibliotheques ; la personne n'installe
rien, et n'a besoin d'Internet ni pour installer ni pour utiliser BudgetBot.
macOS et Linux : le Python de l'ordinateur ; l'installation cree l'environnement
et telecharge une fois les bibliotheques, aux versions exactes de celles du
paquet Windows (requirements-verrouille.txt).

Jamais dans le paquet : tes donnees (base, releves, rapports, modele,
journaux), tes reglages (personnalisation.yaml), les profils, tes raccourcis,
ton identite Tailscale. Une verification finale refuse de produire le zip si
l'un de ces elements -- ou une signature de tes propres operations -- s'y
trouve.

Le Python embarque est une copie de celui qui a cree le .venv (meme version,
memes bibliotheques que celles avec lesquelles BudgetBot est teste), allegee :
ni suite de tests, ni Tk, ni pip.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
sys.path.insert(0, str(RACINE / "outils"))

NOM_RACINE = "BudgetBot"          # dossier unique a l'interieur du zip
SOURCE_README = RACINE / "docs" / "INSTALLATION.md"

FICHIERS = [                      # (source relative, destination relative)
    ("requirements.txt", "requirements.txt"),
    ("config/rules.yaml", "config/rules.yaml"),
    ("outils/creer_raccourcis.py", "outils/creer_raccourcis.py"),
    ("outils/installer.py", "outils/installer.py"),
]
LANCEURS = ["Installer BudgetBot.bat", "Lancer BudgetBot.bat", "Acces mobile.bat"]
FICHIERS_POSIX = [("outils/installer.sh", "outils/installer.sh"),
                  ("outils/lancer.sh", "outils/lancer.sh")]
# Un document, lui, s'ouvre meme en quarantaine : c'est le premier recours quand
# macOS refuse le double-clic sur l'installateur.
LISEZ_MOI_MAC = "SI LE MAC BLOQUE - A LIRE.txt"
TEXTE_MAC_BLOQUE = """\
macOS dit que « Installer BudgetBot » est endommagé, ou qu'il ne peut pas l'ouvrir ?

Le fichier n'est pas abîmé. macOS bloque le double-clic sur tout ce qui arrive par
Internet (WhatsApp, e-mail, navigateur) sans venir d'un éditeur enregistré chez Apple.

Clique sur « Annuler », surtout pas sur « Placer dans la corbeille ». Puis :

  1. Ouvre le Terminal : touches Cmd + Espace, tape Terminal, puis Entrée.
  2. Tape le mot  bash  suivi d'une espace, sans appuyer sur Entrée.
  3. Glisse le fichier « Installer BudgetBot » de ce dossier dans la fenêtre du Terminal.
  4. Appuie sur Entrée.

Si macOS demande si le Terminal peut accéder à un dossier, clique sur OK.

L'installation lève ensuite le blocage pour tout ce dossier : les doubles-clics
fonctionneront (Lancer BudgetBot, Acces mobile).
"""
CIBLES = ("windows", "macos", "linux")
NOM_CIBLE = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}

# Lanceurs a la racine : une ligne qui renvoie au script commun d'outils/.
_ENTETE_MAC = ('#!/bin/bash\n# BudgetBot (macOS) : double-clique ce fichier.\n'
               'cd "$(dirname "$0")" || exit 1\n')
LANCEURS_POSIX = {
    "macos": {
        "Installer BudgetBot.command": _ENTETE_MAC + (
            'bash outils/installer.sh "$@"\ncode=$?\necho\n'
            'if [ $code -eq 0 ]; then echo "  Tu peux fermer cette fenêtre."; '
            'else echo "  L\'installation n\'a pas abouti : lis le message ci-dessus."; fi\n'
            'exit $code\n'),
        "Lancer BudgetBot.command": _ENTETE_MAC + 'bash outils/lancer.sh "$@"\n',
        "Acces mobile.command": _ENTETE_MAC + (
            'bash outils/lancer.sh mobile "$@"\necho\n'
            'echo "  Tu peux fermer cette fenêtre."\n'),
    },
    "linux": {
        "installer.sh": ('#!/usr/bin/env bash\n# BudgetBot (Linux) : ./installer.sh\n'
                         'cd "$(dirname "$0")" || exit 1\nexec bash outils/installer.sh "$@"\n'),
        "lancer.sh": ('#!/usr/bin/env bash\n# BudgetBot (Linux) : ./lancer.sh\n'
                      'cd "$(dirname "$0")" || exit 1\nexec bash outils/lancer.sh "$@"\n'),
        "acces-mobile.sh": ('#!/usr/bin/env bash\n# BudgetBot (Linux) : ./acces-mobile.sh\n'
                            'cd "$(dirname "$0")" || exit 1\n'
                            'exec bash outils/lancer.sh mobile "$@"\n'),
    },
}

# Ce qui ne doit JAMAIS sortir de ta machine (noms de fichiers).
INTERDITS = ["*.db", "*.db-wal", "*.db-shm", "*.db-journal", "*.avant-reinitialisation",
             "personnalisation.yaml", "profil.yaml", "*.joblib", "*.log", "*.lnk"]

# Python embarque : ce qui ne sert pas a BudgetBot.
LIB_EXCLUS = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo",
              "ensurepip", "__pycache__"}
SITE_EXCLUS_DOSSIERS = {"__pycache__", "test", "tests"}
SITE_EXCLUS_RACINE = ["pip", "pip-*", "setuptools", "setuptools-*", "pkg_resources",
                      "_distutils_hack", "distutils-precedence.pth", "budgetbot*",
                      "__editable__*"]


class ErreurPaquet(RuntimeError):
    """Paquet refuse : message destine a l'utilisateur."""


# ---------------------------------------------------------------------------
# Code et configuration
# ---------------------------------------------------------------------------
def config_par_defaut() -> str:
    """config.yaml sans ton acces distant : desactive, aucune identite."""
    from budgetbot import profils
    texte = (RACINE / "config" / "config.yaml").read_text(encoding="utf-8")
    return profils.adapter_config(texte, profils.PORT_WEB_PRINCIPAL,
                                  profils.PORT_DISTANT_PRINCIPAL, [])


def versions_verrouillees() -> str:
    """Les bibliotheques du .venv, versions exactes : celles du paquet Windows,
    avec lesquelles BudgetBot est teste."""
    from importlib import metadata

    ignorees = {"pip", "setuptools", "wheel", "budgetbot"}
    lignes = sorted({f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions()
                     if d.metadata["Name"] and d.metadata["Name"].lower() not in ignorees},
                    key=str.lower)
    return ("# BudgetBot - versions exactes de reference (generees par creer_paquet.py).\n"
            "# Si l'une manque pour ton Python, l'installation se rabat sur\n"
            "# requirements.txt (versions compatibles).\n" + "\n".join(lignes) + "\n")


def copier_code(destination: Path, systeme_cible: str = "windows") -> None:
    for module in sorted((RACINE / "budgetbot").glob("*.py")):
        cible = destination / "budgetbot" / module.name
        cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(module, cible)
    for source, cible in FICHIERS:
        (destination / cible).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(RACINE / source, destination / cible)
    (destination / "config" / "config.yaml").write_text(config_par_defaut(),
                                                         encoding="utf-8")
    if systeme_cible == "windows":
        for lanceur in LANCEURS:
            texte = (RACINE / lanceur).read_bytes().decode("utf-8")
            if any(ord(c) > 127 for c in texte):
                raise ErreurPaquet(f"{lanceur} doit rester en ASCII (cmd le lit avant chcp).")
            # cmd exige des fins de ligne Windows pour ses blocs et ses etiquettes.
            texte = texte.replace("\r\n", "\n").replace("\n", "\r\n")
            (destination / lanceur).write_bytes(texte.encode("ascii"))
    else:
        # bash refuse les fins de ligne Windows : LF partout.
        for source, arrivee in FICHIERS_POSIX:
            texte = (RACINE / source).read_text(encoding="utf-8").replace("\r\n", "\n")
            (destination / arrivee).write_bytes(texte.encode("utf-8"))
        for nom, texte in LANCEURS_POSIX[systeme_cible].items():
            (destination / nom).write_bytes(texte.encode("utf-8"))
        (destination / "requirements-verrouille.txt").write_text(
            versions_verrouillees(), encoding="utf-8")
        if systeme_cible == "macos":
            (destination / LISEZ_MOI_MAC).write_text(TEXTE_MAC_BLOQUE, encoding="utf-8-sig")

    data = destination / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "LISEZ-MOI.txt").write_text(
        "Ce dossier contient tes données BudgetBot : la base de tes opérations\n"
        "(budgetbot.db), les relevés importés et les bilans.\n\n"
        "Sauvegarde-le régulièrement (avec le dossier config), sur une clé USB\n"
        "ou un disque externe. Ne le supprime pas : tes données partiraient avec.\n",
        encoding="utf-8-sig")


# ---------------------------------------------------------------------------
# Python embarque
# ---------------------------------------------------------------------------
def _copier_arbre(source: Path, cible: Path, exclure_dossier, exclure_fichier) -> None:
    for dossier, sous_dossiers, fichiers in os.walk(source):
        relatif = Path(dossier).relative_to(source)
        sous_dossiers[:] = [d for d in sous_dossiers
                            if not exclure_dossier(relatif / d, d)]
        for nom in fichiers:
            if exclure_fichier(relatif / nom, nom):
                continue
            arrivee = cible / relatif / nom
            arrivee.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(dossier) / nom, arrivee)


def copier_python(destination: Path) -> Path:
    """Copie allegee du Python du .venv, bibliotheques comprises."""
    if sys.prefix == sys.base_prefix:
        raise ErreurPaquet("Lance ce script avec le Python du projet : "
                           r".venv\Scripts\python.exe outils\creer_paquet.py")
    base = Path(sys.base_prefix)
    site = Path(sys.prefix) / "Lib" / "site-packages"
    cible = destination / "python"
    cible.mkdir(parents=True)

    for motif in ("python*.exe", "python*.dll", "vcruntime*.dll", "LICENSE.txt"):
        for fichier in base.glob(motif):
            shutil.copy2(fichier, cible / fichier.name)

    _copier_arbre(
        base / "DLLs", cible / "DLLs",
        lambda rel, nom: False,
        lambda rel, nom: nom.lower().startswith(("_tkinter", "tcl", "tk")))

    _copier_arbre(
        base / "Lib", cible / "Lib",
        lambda rel, nom: nom in LIB_EXCLUS,
        lambda rel, nom: nom.endswith(".pyc"))

    def exclure_dossier_site(rel: Path, nom: str) -> bool:
        if nom in SITE_EXCLUS_DOSSIERS:
            return True
        return len(rel.parts) == 1 and any(fnmatch.fnmatch(nom, m) for m in SITE_EXCLUS_RACINE)

    def exclure_fichier_site(rel: Path, nom: str) -> bool:
        if nom.endswith(".pyc"):
            return True
        return len(rel.parts) == 1 and any(fnmatch.fnmatch(nom, m) for m in SITE_EXCLUS_RACINE)

    _copier_arbre(site, cible / "Lib" / "site-packages",
                  exclure_dossier_site, exclure_fichier_site)
    return cible


def environnement_neutre() -> dict[str, str]:
    """Comme sur un PC qui n'a jamais vu Python : ni PATH vers un Python, ni PYTHON*."""
    systeme = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PATH"] = os.pathsep.join([str(Path(systeme) / "System32"), systeme,
                                   str(Path(systeme) / "System32" / "WindowsPowerShell" / "v1.0")])
    env["PYTHONUTF8"] = "1"
    return env


def tester_python(destination: Path) -> str:
    """Le Python embarque demarre seul et trouve TOUTES ses bibliotheques chez lui."""
    script = ("import sys, pandas, numpy, matplotlib, flask, yaml, sklearn, joblib;"
              "import budgetbot.web, budgetbot.rapport, budgetbot.apprentissage;"
              "print(sys.version.split()[0]);print(sys.prefix);"
              "print(all(p.startswith(sys.prefix) for p in sys.path if p and 'site-packages' in p))")
    resultat = subprocess.run(
        [str(destination / "python" / "python.exe"), "-s", "-c", script],
        cwd=destination, capture_output=True, text=True, env=environnement_neutre(),
        timeout=180)
    lignes = resultat.stdout.split()
    if resultat.returncode != 0 or len(lignes) < 3:
        raise ErreurPaquet("Le Python embarqué ne démarre pas :\n"
                           + (resultat.stderr or resultat.stdout)[-1500:])
    version, prefixe, isole = lignes[0], lignes[1], lignes[-1]
    if Path(prefixe).resolve() != (destination / "python").resolve() or isole != "True":
        raise ErreurPaquet(f"Le Python embarqué utilise des fichiers hors du paquet ({prefixe}).")
    return version


# ---------------------------------------------------------------------------
# Verification : rien de personnel
# ---------------------------------------------------------------------------
def _identites() -> set[str]:
    """Tout ce qui t'identifie et ne doit apparaitre dans aucun fichier du paquet."""
    from budgetbot import profils
    trouvees = set()
    for profil in profils.lister():
        trouvees.update(u for u in profil.utilisateurs if u)
    principal = profils.profil_principal()
    adresse = profils.adresse_tailnet(principal)
    if adresse:
        trouvees.add(adresse.split("//", 1)[1].split(":", 1)[0])   # machine.tailnet.ts.net
    tailnet = profils.nom_du_tailnet()
    if tailnet:
        trouvees.add(tailnet)
    maison = Path.home()
    trouvees.update({str(maison), maison.as_posix(), str(RACINE)})
    if len(maison.name) >= 4:
        trouvees.add(maison.name)
    return {t for t in trouvees if len(t) >= 4}


def _signatures_reelles() -> set[str]:
    """Libelles (normalises) de TES operations, pour s'assurer qu'aucun ne fuit."""
    from budgetbot import configuration
    if not configuration.CHEMIN_DB.exists():
        return set()
    connexion = sqlite3.connect(f"file:{configuration.CHEMIN_DB.as_posix()}?mode=ro",
                                uri=True)
    try:
        lignes = connexion.execute("SELECT DISTINCT signature FROM transactions").fetchall()
    finally:
        connexion.close()
    # Plusieurs mots et au moins 10 caracteres : un mot isole (« CARREFOUR »)
    # peut legitimement figurer dans les regles par defaut.
    return {s for (s,) in lignes if s and len(s) >= 10 and " " in s.strip()}


def verifier(destination: Path, textes_supplementaires: dict[str, str] | None = None
             ) -> list[str]:
    """Problemes de confidentialite trouves dans l'arbre du paquet. Vide = OK."""
    from budgetbot.normalisation import masquer

    problemes = []
    for chemin in destination.rglob("*"):
        if not chemin.is_file():
            continue
        relatif = chemin.relative_to(destination).as_posix()
        if any(fnmatch.fnmatch(chemin.name, m) for m in INTERDITS):
            problemes.append(f"fichier interdit : {relatif}")
        if not relatif.startswith("python/") and chemin.suffix.lower() == ".csv":
            problemes.append(f"relevé CSV : {relatif}")
        if relatif.startswith("data/") and relatif != "data/LISEZ-MOI.txt":
            problemes.append(f"donnée personnelle : {relatif}")
        if relatif.startswith("profils/"):
            problemes.append(f"profil : {relatif}")
        if chemin.name == "pyvenv.cfg" or (chemin.suffix == ".pth"
                                           and re.search(r"[A-Za-z]:[\\/]", chemin.read_text(
                                               encoding="utf-8", errors="replace"))):
            problemes.append(f"chemin absolu de ta machine : {relatif}")

    textes = dict(textes_supplementaires or {})
    for chemin in destination.rglob("*"):
        if (chemin.is_file() and not chemin.relative_to(destination).as_posix().startswith("python/")
                and chemin.suffix.lower() in (".py", ".yaml", ".txt", ".bat", ".md",
                                              ".sh", ".command")):
            textes[chemin.relative_to(destination).as_posix()] = chemin.read_text(
                encoding="utf-8-sig", errors="replace")

    identites = _identites()
    signatures = _signatures_reelles()
    for nom, contenu in textes.items():
        for identite in identites:
            if identite.lower() in contenu.lower():
                problemes.append(f"identité personnelle dans {nom}")
        for sig in signatures:
            if sig in contenu.upper():
                # Jamais le libelle en clair, meme dans ce message.
                problemes.append(f"libellé de tes opérations dans {nom} : {masquer(sig)}")
    return problemes


# ---------------------------------------------------------------------------
# README.pdf et zip
# ---------------------------------------------------------------------------
def taille(dossier: Path) -> int:
    return sum(f.stat().st_size for f in dossier.rglob("*") if f.is_file())


def texte_readme(octets: int) -> str:
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
            "août", "septembre", "octobre", "novembre", "décembre"]
    jour = date.today()
    # Arrondi au 50 Mo superieur, avec la marge des donnees a venir.
    mo = (octets // (1024 * 1024) // 50 + 2) * 50
    texte = SOURCE_README.read_text(encoding="utf-8")
    return (texte.replace("{TAILLE}", f"{mo} Mo")
                 .replace("{VERSION}", f"{jour.day} {mois[jour.month - 1]} {jour.year}"))


def ecrire_readme(destination: Path, texte: str) -> Path:
    import notice_pdf
    chemin = destination / "README.pdf"
    titre = "BudgetBot — installation et prise en main"
    notice_pdf.imprimer_pdf(
        notice_pdf.page_html(notice_pdf.markdown_vers_html(texte, tableau_infos=False),
                             titre),
        chemin)
    return chemin


def _executable(nom: str) -> bool:
    return nom.endswith((".sh", ".command"))


def zipper(destination: Path, chemin_zip: Path, unix: bool = False) -> tuple[int, int]:
    """Zip avec un unique dossier BudgetBot/. Retourne (fichiers, plus long chemin).

    unix=True (macOS) : droits Unix dans le zip, sinon l'Utilitaire d'archive
    rend les scripts .command non executables.
    """
    chemin_zip.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin_zip.with_name(chemin_zip.name + ".partiel")
    nombre, plus_long = 0, 0
    with zipfile.ZipFile(temporaire, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as archive:
        for chemin in sorted(destination.rglob("*")):
            if chemin.is_file():
                nom = f"{NOM_RACINE}/{chemin.relative_to(destination).as_posix()}"
                if unix:
                    info = zipfile.ZipInfo.from_file(chemin, nom)
                    info.create_system = 3                    # Unix
                    info.external_attr = (0o100755 if _executable(nom) else 0o100644) << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, chemin.read_bytes())
                else:
                    archive.write(chemin, nom)
                nombre += 1
                plus_long = max(plus_long, len(nom))
    temporaire.replace(chemin_zip)
    return nombre, plus_long


def tarer(destination: Path, chemin_tar: Path) -> tuple[int, int]:
    """Archive .tar.gz (Linux), droits Unix compris."""
    chemin_tar.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin_tar.with_name(chemin_tar.name + ".partiel")
    nombre, plus_long = 0, 0

    def droits(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if (info.isdir() or _executable(info.name)) else 0o644
        return info

    with tarfile.open(temporaire, "w:gz", compresslevel=6) as archive:
        archive.add(destination, NOM_RACINE, recursive=False, filter=droits)
        for chemin in sorted(destination.rglob("*")):
            nom = f"{NOM_RACINE}/{chemin.relative_to(destination).as_posix()}"
            archive.add(chemin, nom, recursive=False, filter=droits)
            if chemin.is_file():
                nombre += 1
                plus_long = max(plus_long, len(nom))
    temporaire.replace(chemin_tar)
    return nombre, plus_long


# ---------------------------------------------------------------------------
def construire(destination: Path, avec_python: bool = True, cible: str = "windows",
               readme: Path | None = None) -> dict:
    """Arbre complet du paquet dans `destination` (qui doit etre vide).

    `readme` : README.pdf deja produit pour une autre cible (le meme pour toutes).
    """
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise ErreurPaquet(f"Le dossier de construction n'est pas vide : {destination}")
    copier_code(destination, cible)
    infos = {"python": None}
    if avec_python and cible == "windows":
        copier_python(destination)
        infos["python"] = tester_python(destination)
    (destination / "VERSION.txt").write_text(
        f"BudgetBot — paquet {NOM_CIBLE[cible]} du {date.today().isoformat()}\n"
        + (f"Python {infos['python']} embarqué, avec ses bibliothèques.\n"
           if infos["python"] else
           "Python de l'ordinateur ; bibliothèques téléchargées à l'installation.\n"
           if cible != "windows" else ""),
        encoding="utf-8-sig")

    texte = texte_readme(taille(destination) if cible == "windows" else 300 * 1024 * 1024)
    problemes = verifier(destination, {"README.pdf (source)": texte})
    if problemes:
        raise ErreurPaquet("Paquet refusé, des éléments personnels s'y trouvent :\n  - "
                           + "\n  - ".join(sorted(set(problemes))))
    if readme:
        shutil.copy2(readme, destination / "README.pdf")
    else:
        ecrire_readme(destination, texte)
    infos["octets"] = taille(destination)
    return infos


def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description="Créer le paquet autonome de BudgetBot.")
    analyseur.add_argument("--sortie", default=str(RACINE / "dist"),
                           help="dossier du zip (défaut : dist)")
    analyseur.add_argument("--dossier", help="construire l'arbre ici, sans zip (tests)")
    analyseur.add_argument("--sans-python", action="store_true",
                           help="sans le Python embarqué (tests rapides)")
    analyseur.add_argument("--cible", choices=(*CIBLES, "toutes"), default="toutes",
                           help="système visé (défaut : les trois)")
    args = analyseur.parse_args(argv)

    cibles = list(CIBLES) if args.cible == "toutes" else [args.cible]
    if "windows" in cibles and sys.platform != "win32" and not args.sans_python:
        print("  Le paquet Windows embarque le Python de Windows : lance ce script sous "
              "Windows (ou --cible macos / linux).")
        return 1

    travail = Path(args.dossier) if args.dossier else Path(
        tempfile.mkdtemp(prefix="budgetbot_paquet_"))
    readme = None
    try:
        for cible in cibles:
            arbre = (travail / cible if len(cibles) > 1 else travail) if args.dossier \
                else travail / cible / NOM_RACINE
            print(f"\n  {NOM_CIBLE[cible]} : construction dans {arbre} ...")
            infos = construire(arbre, avec_python=not args.sans_python, cible=cible,
                               readme=readme)
            readme = readme or arbre / "README.pdf"
            if cible == "windows":
                print(f"  Python embarqué : {infos['python'] or 'non (option --sans-python)'}")
            print(f"  Taille : {infos['octets'] / 1024 / 1024:.0f} Mo")
            print("  Vérification de confidentialité : rien de personnel.")
            if args.dossier:
                continue
            jour = date.today().isoformat()
            if cible == "linux":
                archive = Path(args.sortie) / f"BudgetBot-Linux-{jour}.tar.gz"
                nombre, plus_long = tarer(arbre, archive)
            else:
                archive = Path(args.sortie) / f"BudgetBot-{NOM_CIBLE[cible]}-{jour}.zip"
                nombre, plus_long = zipper(arbre, archive, unix=(cible == "macos"))
            taille_mo = archive.stat().st_size / 1024 / 1024
            print(f"  Archive : {archive} ({taille_mo:.1f} Mo, {nombre} fichiers)")
            if cible == "windows" and plus_long > 180:
                print("  /!\\ Chemins longs : conseille d'extraire dans un dossier court "
                      "(ex. Documents), pas dans un sous-sous-dossier.")
        if not args.dossier and readme:
            # README.pdf aussi a cote des archives : a lire ou a envoyer avant.
            copie = Path(args.sortie) / "README.pdf"
            shutil.copy2(readme, copie)
            print(f"\n  README : {copie}")
        return 0
    except ErreurPaquet as exc:
        print(f"\n  {exc}\n")
        return 1
    finally:
        if not args.dossier:
            shutil.rmtree(travail, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
