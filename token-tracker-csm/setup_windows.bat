@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

REM ============================================================
REM  Token Tracker - Start (Windows)
REM  Doppelklick genuegt. Fragt einmalig nach der E-Mail und
REM  startet dann das Tracking im Hintergrund.
REM ============================================================

REM 1) Python vorhanden?
python --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo   Python ist nicht installiert oder nicht im PATH.
  echo   Bitte Python 3 aus dem Software Center / python.org installieren.
  echo   Bei der Installation "Add Python to PATH" anhaken.
  echo.
  pause
  exit /b 1
)

REM 2) E-Mail aus .env lesen
set "EMAIL="
for /f "tokens=1,* delims==" %%a in ('findstr /b "TOKEN_TRACKER_EMAIL=" .env') do set "EMAIL=%%b"

REM Falls Platzhalter oder leer -> abfragen
if "%EMAIL%"=="deine.email@sap.com" set "EMAIL="
if "%EMAIL%"=="" (
  echo.
  set /p EMAIL="Bitte deine SAP-E-Mail eingeben (z.B. max.mustermann@sap.com): "
  if "!EMAIL!"=="" (
    echo Keine E-Mail eingegeben. Vorgang abgebrochen.
    pause
    exit /b 1
  )
  REM .env neu schreiben: alte E-Mail-Zeile raus, neue rein
  (for /f "usebackq delims=" %%L in (".env") do (
     echo %%L | findstr /b "TOKEN_TRACKER_EMAIL=" >nul || echo %%L
  )) > .env.tmp
  echo TOKEN_TRACKER_EMAIL=!EMAIL!>> .env.tmp
  move /y .env.tmp .env >nul
)

REM 3) Testlauf
echo.
echo   Teste Verbindung zum Dashboard ...
python watcher.py --once

REM 4) Dauerhaft im Hintergrund starten (ohne Konsolenfenster)
set "PYW=pythonw"
where pythonw >nul 2>nul || set "PYW=python"
start "TokenTracker" /min %PYW% watcher.py

echo.
echo   ============================================
echo   Token Tracker gestartet fuer: !EMAIL!
echo   Er sendet ab jetzt alle 5 Minuten automatisch.
echo   Dieses Fenster kann geschlossen werden.
echo   ============================================
echo.
timeout /t 8
endlocal
