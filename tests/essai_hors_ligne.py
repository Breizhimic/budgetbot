r"""Copie hors ligne : le VRAI service worker, face a une instance jetable.

    .venv\Scripts\python.exe tests\essai_hors_ligne.py

Le service worker est du JavaScript : l'essai le fait tourner dans Node.js
(tests/essai_service_worker.mjs), avec un Cache Storage simule, contre un
BudgetBot lance pour l'occasion sur des ports libres, avec des donnees de
demonstration. Sans Node.js, l'essai est ignore (code 0, message explicite).
Ne touche ni a la vraie base, ni a la vraie configuration.
"""

import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from budgetbot import configuration, profils  # noqa: E402


def _port_libre() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("  Node.js absent : essai du service worker ignore.")
        return 0
    harnais = RACINE / "tests" / "essai_service_worker.mjs"
    tmp = Path(tempfile.mkdtemp(prefix="bb_hors_ligne_"))
    try:
        port, port_distant = _port_libre(), _port_libre()
        dossier = tmp / "config"
        dossier.mkdir()
        texte = (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8")
        (dossier / "config.yaml").write_text(
            profils.adapter_config(texte, port, port_distant, []), encoding="utf-8")
        shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier / "rules.yaml")
        perso = dossier / "personnalisation.yaml"
        perso.write_text("mobile:\n  copie_hors_ligne: true\n", encoding="utf-8")

        budgetbot = [sys.executable, "-s", "-m", "budgetbot",
                     "--config", str(dossier / "config.yaml"),
                     "--regles", str(dossier / "rules.yaml"),
                     "--db", str(tmp / "data" / "budgetbot.db")]
        subprocess.run([*budgetbot, "demo", "--sortie", str(tmp / "demo.csv")],
                       cwd=RACINE, capture_output=True, check=True)
        subprocess.run([*budgetbot, "importer", str(tmp / "demo.csv")],
                       cwd=RACINE, capture_output=True, check=True)

        serveur = subprocess.Popen([*budgetbot, "web", "--sans-navigateur"], cwd=RACINE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            origine = f"http://127.0.0.1:{port}"
            fin = time.monotonic() + 45
            while True:
                try:
                    urllib.request.urlopen(origine + "/", timeout=5).close()
                    break
                except OSError:
                    if time.monotonic() > fin:
                        print("  Le BudgetBot d'essai n'a pas demarre.")
                        return 1
                    time.sleep(0.5)
            return subprocess.run([node, str(harnais), origine, str(perso)]).returncode
        finally:
            serveur.terminate()
            try:
                serveur.wait(10)
            except subprocess.TimeoutExpired:
                serveur.kill()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
