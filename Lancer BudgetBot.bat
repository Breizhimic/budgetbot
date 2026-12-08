@echo off
rem ===========================================================================
rem  BudgetBot - lanceur
rem  Double-clique ce fichier (ou le raccourci du dossier Raccourcis).
rem  L'interface s'ouvre dans ton navigateur. Ferme cette fenetre pour arreter.
rem ===========================================================================

rem UTF-8 pour la console ET pour Python, sinon les accents sortent en charabia.
chcp 65001 >nul
set PYTHONUTF8=1

title BudgetBot - ferme cette fenetre pour arreter

rem Se placer dans le dossier du projet, quel que soit l'endroit d'ou on lance.
cd /d "%~dp0"

rem Python fourni avec le paquet (python\) ou environnement de developpement (.venv\).
set "PY=python\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo.
    echo   L'environnement Python est introuvable.
    echo.
    echo   Si tu as recu BudgetBot dans un fichier .zip : extrais-le d'abord
    echo   ^(clic droit sur le .zip, Extraire tout^), puis relance ce fichier
    echo   depuis le dossier extrait.
    echo.
    echo   Sinon, ouvre un terminal dans ce dossier et lance une seule fois :
    echo       python -m venv .venv
    echo       .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

echo.
echo   Demarrage de BudgetBot...
echo.

"%PY%" -s -m budgetbot web

rem On arrive ici quand le serveur s'arrete (Ctrl+C, ou erreur).
echo.
echo   BudgetBot est arrete.
echo.
pause
