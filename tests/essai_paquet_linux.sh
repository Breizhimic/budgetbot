#!/usr/bin/env bash
# Paquet Linux, comme chez la personne, sous Linux ou WSL. Depuis Git Bash :
#   MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-22.04 -- bash \
#     /mnt/c/Dev/BudgetBot/tests/essai_paquet_linux.sh /mnt/c/Dev/BudgetBot/dist/BudgetBot-Linux-....tar.gz
#
# Installation, demarrage comme depuis le menu, import, sauvegarde, arret, recette
# complete avec le Python du paquet. Faux dossier personnel (rien dans le vrai menu
# ni le vrai demarrage de la session), ports d'essai 8899/8897, banc supprime a la fin.
set -u
ARCHIVE="$1"
PROJET="$(cd "$(dirname "$0")/.." && pwd)"
PIP_CACHE="$HOME/.cache/pip"
BANC="$HOME/.cache/budgetbot-essais/paquet"
rm -rf "$BANC" && mkdir -p "$BANC/fauxhome9"
trap 'rm -rf "$BANC"' EXIT
export HOME="$BANC/fauxhome9" XDG_DATA_HOME="$BANC/fauxhome9/.local/share" \
       XDG_CONFIG_HOME="$BANC/fauxhome9/.config" PIP_CACHE_DIR="$PIP_CACHE"
cd "$BANC" && tar xzf "$ARCHIVE" && cd BudgetBot || exit 1
sed -i 's/^  port: 8765/  port: 8899/; s/^  port: 8766/  port: 8897/' config/config.yaml

echo "== installation"
./installer.sh --demarrage non --sans-lancer --ancienne-version non --sauvegarde non \
  >"$BANC/installation.txt" 2>&1
echo "code installation : $?"
.venv/bin/python3 -c "import sys, pandas; print('Python', sys.version.split()[0], '| pandas', pandas.__version__)"
ls "$XDG_DATA_HOME/applications"

echo "== demarrage comme depuis le menu"
env BUDGETBOT_SANS_CONSOLE=1 PYTHONUTF8=1 .venv/bin/python3 -s -m budgetbot ouvrir --sans-navigateur
sleep 1
curl -s -o /dev/null -w "GET / : %{http_code}\n" http://127.0.0.1:8899/
curl -s -o /dev/null -w "GET /reglages : %{http_code}\n" http://127.0.0.1:8899/reglages

echo "== import, sauvegarde"
.venv/bin/python3 -s -m budgetbot demo --sortie "$BANC/demo.csv" >/dev/null
.venv/bin/python3 -s -m budgetbot importer "$BANC/demo.csv" >/dev/null 2>&1
.venv/bin/python3 -s -m budgetbot etat 2>&1 | grep "rations  "
.venv/bin/python3 -s -m budgetbot sauvegarder --sortie "$BANC/s.zip" 2>&1 | grep "contenu"

echo "== arret"
.venv/bin/python3 -s -m budgetbot arreter
sleep 1
curl -s -o /dev/null -w "apres arret : %{http_code}\n" http://127.0.0.1:8899/

echo "== recette"
rm -f data/budgetbot.db data/budgetbot.db-wal data/budgetbot.db-shm
cp -r "$PROJET/tests" . && cp "$PROJET"/outils/*.py outils/
PYTHONUTF8=1 timeout 1200 .venv/bin/python3 -s tests/recette.py >"$BANC/recette.txt" 2>&1
echo "code recette : $?  OK=$(grep -c '^  OK' "$BANC/recette.txt")"
grep -n -B 3 "^  ECHEC" "$BANC/recette.txt" | head -40
grep -A 14 "Traceback" "$BANC/recette.txt" | tail -16
tail -4 "$BANC/recette.txt" | head -2
