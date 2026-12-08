r"""Paquet Windows, comme chez la personne.

    .venv\Scripts\python.exe tests\essai_paquet_windows.py dist\BudgetBot-Windows-....zip

Installation neuve (A), utilisation, A en marche comme au demarrage de session ;
puis seconde copie (B) installee a cote, qui reprend A ; enfin la recette avec le
Python embarque.

Dossier jetable, ports d'essai 8899/8897 : ni le Bureau, ni le dossier Demarrage,
ni ton instance (8765/8766), ni Tailscale ne sont touches. L'ancienne installation
est designee (--ancienne-version) : la detection automatique lirait tes vrais
raccourcis.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ZIP = Path(sys.argv[1]).resolve()
TRAVAIL = Path(tempfile.mkdtemp(prefix="bb_essai_windows_"))
PROJET = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")

systeme = os.environ.get("SystemRoot", r"C:\Windows")
env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
env["PATH"] = os.pathsep.join([rf"{systeme}\System32", systeme,
                               rf"{systeme}\System32\WindowsPowerShell\v1.0"])
env["PYTHONUTF8"] = "1"
echecs = 0


def verifier(cond, msg):
    global echecs
    echecs += not cond
    print(("  OK     " if cond else "  ECHEC  ") + msg, flush=True)


def ecoute(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def attendre(condition, delai=40):
    fin = time.time() + delai
    while time.time() < fin:
        if condition():
            return True
        time.sleep(0.5)
    return False


def budgetbot(racine, *arguments, delai=300):
    return subprocess.run([str(racine / "python" / "python.exe"), "-s", "-m", "budgetbot",
                           *arguments], cwd=racine, env=env, capture_output=True,
                          timeout=delai, encoding="utf-8", errors="replace")


def installer(racine, *options):
    return subprocess.run(["cmd", "/c", "call", str(racine / "Installer BudgetBot.bat"),
                           "--demarrage", "non", "--sans-bureau", "--sans-lancer", *options],
                          cwd=racine, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=300, encoding="utf-8", errors="replace")


if ecoute(8899) or ecoute(8897):
    sys.exit("Ports d'essai 8899/8897 deja pris.")
service_a = None
try:
    for nom in ("A", "B"):
        with zipfile.ZipFile(ZIP) as archive:
            archive.extractall(TRAVAIL / nom)
    A, B = TRAVAIL / "A" / "BudgetBot", TRAVAIL / "B" / "BudgetBot"
    verifier((A / "python" / "python.exe").exists() and (A / "README.pdf").exists()
             and (A / "Installer BudgetBot.bat").exists(),
             "zip Windows : Python embarque, README.pdf, lanceurs")
    sys.path.insert(0, str(PROJET))
    from budgetbot import profils
    config_a = A / "config" / "config.yaml"
    config_a.write_text(profils.adapter_config(config_a.read_text(encoding="utf-8"),
                                               8899, 8897, []), encoding="utf-8")

    # 1. Installation neuve
    r = installer(A, "--ancienne-version", "non", "--sauvegarde", "non")
    verifier(r.returncode == 0 and "C'est prêt" in r.stdout, "installation neuve : code 0")
    verifier((A / "Raccourcis" / "BudgetBot.lnk").exists()
             and (A / "Raccourcis" / "Arrêter BudgetBot.lnk").exists(),
             "raccourcis Windows crees")

    # 2. Utilisation, puis A en marche comme au demarrage de session
    budgetbot(A, "demo", "--sortie", str(TRAVAIL / "demo.csv"))
    budgetbot(A, "importer", str(TRAVAIL / "demo.csv"))
    budgetbot(A, "regles", "--ajouter", "PHARMACIE=sante")
    (A / "config" / "personnalisation.yaml").write_text("budgets:\n  loisirs: 123\n",
                                                        encoding="utf-8")
    service_a = subprocess.Popen([str(A / "python" / "pythonw.exe"), "-s", "-m", "budgetbot",
                                  "service"], cwd=A, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    verifier(attendre(lambda: ecoute(8899)), "A demarre (port 8899)")
    with urllib.request.urlopen("http://127.0.0.1:8899/reglages", timeout=60) as rep:
        verifier("Télécharger une sauvegarde" in rep.read().decode("utf-8"),
                 "Reglages : sauvegarde proposee")
    requete = urllib.request.Request("http://127.0.0.1:8899/sauvegarde", data=b"", method="POST")
    with urllib.request.urlopen(requete, timeout=120) as rep:
        verifier(rep.read()[:2] == b"PK", "sauvegarde telechargee depuis le service en marche")

    # 3. B installe a cote, reprend A : l'arret d'une instance en marche est le
    #    cas que le filtre « -State Listen » ratait sous Windows build 26300.
    r = installer(B, "--ancienne-version", str(A))
    print("\n".join("    " + l for l in r.stdout.splitlines()
                    if "Repris" in l or "Attention" in l or "pas abouti" in l))
    verifier(r.returncode == 0, "installation de B avec reprise : code 0")
    verifier(attendre(lambda: service_a.poll() is not None, 20) and not ecoute(8899),
             "A (pythonw du paquet, lance comme au demarrage) arretee par l'installation")
    verifier("opérations         : 208" in budgetbot(B, "etat").stdout,
             "B : 208 operations reprises")
    verif = subprocess.run(
        [str(B / "python" / "python.exe"), "-s", "-c",
         "from budgetbot import configuration, stockage; c = configuration.charger(); "
         "k = stockage.connexion(None); print(c.budget_mensuel('loisirs', '2026-10'), "
         "[r['motif'] for r in stockage.regles_apprises(k)], c.web['port'])"],
        cwd=B, env=env, capture_output=True, text=True, encoding="utf-8")
    verifier(verif.stdout.split() == ["123.0", "['PHARMACIE']", "8899"],
             f"B : budget, regle et ports repris ({verif.stdout.strip()})")
    r = budgetbot(B, "ouvrir", "--sans-navigateur", delai=120)
    verifier(r.returncode == 0 and attendre(lambda: ecoute(8899), 30), "B demarre sur 8899")
    r = budgetbot(B, "arreter", delai=60)
    verifier(r.returncode == 0 and "est arrêté" in r.stdout
             and attendre(lambda: not ecoute(8899), 15), "« arreter » arrete vraiment B")

    # 4. Recette avec le Python embarque
    shutil.copytree(PROJET / "tests", B / "tests")
    for outil in ("creer_paquet.py", "notice_pdf.py", "installer.sh", "lancer.sh"):
        shutil.copy(PROJET / "outils" / outil, B / "outils" / outil)
    env_recette = dict(env)
    if shutil.which("node"):
        env_recette["PATH"] += os.pathsep + str(Path(shutil.which("node")).parent)
    r = subprocess.run([str(B / "python" / "python.exe"), "-s", r"tests\recette.py"], cwd=B,
                       env=env_recette, capture_output=True, timeout=1500, encoding="utf-8",
                       errors="replace")
    lignes = r.stdout.splitlines()
    nb_ok = sum(l.startswith("  OK") for l in lignes)
    nb_echec = sum(l.startswith("  ECHEC") for l in lignes)
    verifier(r.returncode == 0 and nb_echec == 0,
             f"recette avec le Python embarque : {nb_ok} OK, {nb_echec} ECHEC")
    for l in lignes:
        if l.startswith("  ECHEC"):
            print("    ", l)
    if r.returncode not in (0, 1):
        print(r.stderr[-2000:])
finally:
    if service_a and service_a.poll() is None:
        service_a.kill()
    shutil.rmtree(TRAVAIL, ignore_errors=True)
print("\n  WINDOWS : " + ("tout passe." if not echecs else f"{echecs} ECHEC(S)"))
sys.exit(1 if echecs else 0)
