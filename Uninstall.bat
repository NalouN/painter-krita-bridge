@echo off
title Krita Bridge
set "SCRIPT=%~dp0files\install.ps1"
if not exist "%SCRIPT%" set "SCRIPT=%~dp0install.ps1"
if not exist "%SCRIPT%" (
    echo.
    echo  Extract the zip first: right-click the zip, "Extract All", then run this file from the extracted folder.
    echo  Decompresse d'abord le zip : clic droit, "Extraire tout", puis relance ce fichier depuis le dossier extrait.
    echo.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" -Uninstall
echo.
pause
