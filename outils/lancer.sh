#!/usr/bin/env bash
# BudgetBot - lanceur en fenetre de terminal (macOS, Linux), pour le depannage :
# l'interface s'ouvre dans le navigateur, les messages s'affichent ici.
# Fermer la fenetre (ou Ctrl+C) arrete BudgetBot.
#   lancer.sh            interface locale
#   lancer.sh mobile     acces depuis le telephone (Tailscale)

cd "$(dirname "$0")/.." || exit 1
export PYTHONUTF8=1
PY=.venv/bin/python3
[ -x "$PY" ] || PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  echo
  echo "  BudgetBot n'est pas encore installé sur cet ordinateur : lance d'abord"
  echo "  « Installer BudgetBot »."
  exit 1
fi

if [ "$1" = "mobile" ]; then
  shift
  "$PY" -s -m budgetbot mobile "$@"
  exit $?
fi

echo
echo "  Démarrage de BudgetBot... (Ctrl+C ou fermer la fenêtre pour l'arrêter)"
echo
"$PY" -s -m budgetbot web
echo
echo "  BudgetBot est arrêté."
