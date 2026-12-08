@echo off
rem ===========================================================================
rem  BudgetBot - installation
rem  Double-clique ce fichier apres avoir extrait le .zip. Il cree le raccourci
rem  "BudgetBot" sur le Bureau puis ouvre BudgetBot. Rien n'est installe
rem  ailleurs que dans ce dossier, aucune connexion Internet n'est utilisee.
rem ===========================================================================

chcp 65001 >nul
set PYTHONUTF8=1
title Installation de BudgetBot
cd /d "%~dp0"

if not exist "python\python.exe" (
    echo.
    echo   Il manque le dossier "python" a cote de ce fichier.
    echo.
    echo   Tu as sans doute ouvert ce fichier depuis l'interieur du .zip.
    echo   Fais d'abord : clic droit sur le fichier .zip, puis "Extraire tout",
    echo   puis double-clique sur "Installer BudgetBot" dans le dossier extrait.
    echo.
    pause
    exit /b 1
)

"python\python.exe" -s outils\installer.py %*
set CODE=%ERRORLEVEL%

echo.
if not "%CODE%"=="0" (
    echo   L'installation n'a pas abouti. Lis le message ci-dessus.
) else (
    echo   Tu peux fermer cette fenetre.
)
echo.
pause
exit /b %CODE%
