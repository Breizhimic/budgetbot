#!/usr/bin/env bash
# =============================================================================
#  BudgetBot - installation sous macOS et Linux.
#
#  1. trouve un Python 3.10 ou plus recent sur l'ordinateur ;
#  2. cree l'environnement .venv DANS ce dossier (rien ailleurs, aucun droit
#     administrateur) ;
#  3. telecharge les bibliotheques gratuites (pandas, matplotlib, Flask,
#     scikit-learn...) depuis PyPI, le depot officiel de Python : la seule
#     etape qui utilise Internet, et aucune donnee personnelle n'est envoyee ;
#  4. lance l'installation commune (outils/installer.py) : raccourcis,
#     demarrage automatique, reprise d'une ancienne version ou d'une sauvegarde.
#
#  Lance par « Installer BudgetBot.command » (macOS) ou « installer.sh » (Linux).
#  Compatible avec le bash 3.2 de macOS.
# =============================================================================

cd "$(dirname "$0")/.." || exit 1
RACINE="$(pwd)"
SYSTEME="$(uname -s)"
export PYTHONUTF8=1

echo
echo "  Installation de BudgetBot"
echo "  -------------------------"
echo "  Dossier : $RACINE"

if [ "$SYSTEME" = "Darwin" ]; then
  # Fichiers venus d'Internet : macOS les met « en quarantaine » et refuse de
  # les ouvrir d'un double-clic. On leve la marque sur CE dossier seulement.
  xattr -dr com.apple.quarantine "$RACINE" 2>/dev/null || true
fi
# Lance par « bash fichier », ou apres un transfert qui perd les droits : les
# lanceurs doivent redevenir executables pour les prochains double-clics.
chmod +x ./*.command ./*.sh outils/*.sh 2>/dev/null || true

version_ok() {
  "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

trouver_python() {
  candidats=""
  if [ "$SYSTEME" = "Darwin" ]; then
    # python.org, puis Homebrew (Mac Apple et Mac Intel).
    for v in 3.14 3.13 3.12 3.11 3.10; do
      candidats="$candidats /Library/Frameworks/Python.framework/Versions/$v/bin/python3"
    done
    candidats="$candidats /opt/homebrew/bin/python3 /usr/local/bin/python3"
  fi
  for nom in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    chemin="$(command -v "$nom" 2>/dev/null)" && candidats="$candidats $chemin"
  done
  for chemin in $candidats; do
    [ -x "$chemin" ] || continue
    # macOS : /usr/bin/python3 renvoie aux outils de developpement d'Apple ; s'ils
    # manquent, il ouvre une fenetre d'installation. Seulement s'ils sont la.
    if [ "$SYSTEME" = "Darwin" ] && [ "$chemin" = "/usr/bin/python3" ] \
        && ! xcode-select -p >/dev/null 2>&1; then
      continue
    fi
    if version_ok "$chemin"; then
      echo "$chemin"
      return 0
    fi
  done
  return 1
}

PY="$(trouver_python)"
if [ -z "$PY" ]; then
  echo
  echo "  Python 3.10 (ou plus récent) est introuvable sur cet ordinateur."
  if [ "$SYSTEME" = "Darwin" ]; then
    echo "  Installe-le depuis https://www.python.org/downloads/ (bouton jaune"
    echo "  « Download Python »), puis relance cette installation."
  else
    echo "  Installe-le avec le gestionnaire de paquets de ta distribution :"
    echo "    sudo apt install python3        (Debian, Ubuntu, Mint)"
    echo "    sudo dnf install python3        (Fedora)"
    echo "    sudo pacman -S python           (Arch, Manjaro)"
    echo "  puis relance cette installation."
  fi
  exit 1
fi
echo "  Python : $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

if [ ! -x .venv/bin/python3 ] && [ ! -x .venv/bin/python ]; then
  echo "  Préparation de l'environnement Python de BudgetBot (dossier .venv)..."
  if ! "$PY" -m venv .venv >/dev/null 2>&1; then
    # Debian, Ubuntu : Python sans son module « ensurepip » (paquet python3-venv
    # absent). Environnement sans pip, puis pip depuis le site officiel de Python :
    # pas besoin de sudo.
    rm -rf .venv
    if ! "$PY" -m venv --without-pip .venv; then
      echo
      echo "  Impossible de créer l'environnement Python. Sous Debian ou Ubuntu :"
      echo "    sudo apt install python3-venv"
      echo "  puis relance cette installation."
      rm -rf .venv
      exit 1
    fi
    echo "  Installation de pip (site officiel de Python)..."
    if ! .venv/bin/python3 -c "import urllib.request as u; u.urlretrieve('https://bootstrap.pypa.io/get-pip.py', '.venv/get-pip.py')" \
        || ! .venv/bin/python3 .venv/get-pip.py -q --disable-pip-version-check; then
      echo
      echo "  Échec. Vérifie ta connexion Internet, ou installe python3-venv"
      echo "  (sudo apt install python3-venv), puis relance cette installation."
      rm -rf .venv
      exit 1
    fi
    rm -f .venv/get-pip.py
  fi
fi
VENV_PY=.venv/bin/python3
[ -x "$VENV_PY" ] || VENV_PY=.venv/bin/python

if ! "$VENV_PY" -s -c 'import pandas, numpy, matplotlib, flask, yaml, sklearn, joblib' \
    >/dev/null 2>&1; then
  echo
  echo "  Téléchargement des bibliothèques gratuites de BudgetBot (pandas, matplotlib,"
  echo "  Flask, scikit-learn...) depuis PyPI, le dépôt officiel de Python : environ"
  echo "  150 Mo. C'est la seule étape qui utilise Internet ; aucune de tes données"
  echo "  n'est envoyée."
  echo
  installe=1
  if [ -f requirements-verrouille.txt ]; then
    # Les versions exactes avec lesquelles BudgetBot est teste...
    "$VENV_PY" -m pip install --disable-pip-version-check --no-input --prefer-binary \
      -r requirements-verrouille.txt && installe=0
  fi
  if [ $installe -ne 0 ]; then
    # ... ou, pour un Python plus ancien ou plus recent, les versions compatibles.
    echo "  Versions compatibles avec ce Python..."
    "$VENV_PY" -m pip install --disable-pip-version-check --no-input --prefer-binary \
      -r requirements.txt && installe=0
  fi
  if [ $installe -ne 0 ]; then
    echo
    echo "  Le téléchargement a échoué. Vérifie ta connexion Internet, puis relance"
    echo "  cette installation (ce qui est déjà téléchargé est gardé)."
    exit 1
  fi
fi

exec "$VENV_PY" -s outils/installer.py "$@"
