@echo off
rem ===========================================================================
rem  BudgetBot - acces depuis le telephone (via Tailscale)
rem  Double-clique ce fichier : il verifie Tailscale, active ou desactive
rem  l'acces, puis affiche le code a scanner avec le telephone.
rem ===========================================================================

chcp 65001 >nul
set PYTHONUTF8=1
title BudgetBot - acces depuis le telephone
cd /d "%~dp0"

rem Python fourni avec le paquet (python\) ou environnement de developpement (.venv\).
set "PY=python\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo.
    echo   Il manque le dossier "python" a cote de ce fichier.
    echo   Extrais d'abord le fichier .zip en entier, puis relance ce fichier
    echo   depuis le dossier extrait.
    echo.
    pause
    exit /b 1
)

"%PY%" -s -m budgetbot mobile %*
echo.
pause
