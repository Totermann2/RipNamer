@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Serien umbenennen / Series Renamer
echo Die Oberflaeche oeffnet sich gleich im Browser. Dieses Fenster bitte offen lassen.
echo The app opens in your browser in a moment. Please keep this window open.
echo.
python app.py
if errorlevel 1 (
  echo.
  echo Fehler beim Start - ist Python installiert? Siehe README.
  echo Start failed - is Python installed? See README.
)
pause
