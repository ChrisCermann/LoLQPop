@echo off
rem Starts LoLQPop. On first run a virtual environment is created.
chcp 65001 >nul
cd /d "%~dp0"
title LoLQPop

if not exist ".venv\Scripts\python.exe" (
    echo Erstinstallation: virtuelle Umgebung wird angelegt ...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo.
        echo Python wurde nicht gefunden. Bitte Python 3.11 oder neuer installieren:
        echo https://www.python.org/downloads/  ^(Haken bei "Add python.exe to PATH" setzen^)
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo Python 3.11 oder neuer wird benoetigt. Bitte aktualisieren und den Ordner .venv loeschen.
    pause
    exit /b 1
)

rem Quick when everything is installed already, installs new requirements after updates
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo Installation der Pakete fehlgeschlagen. Internetverbindung pruefen.
    pause
    exit /b 1
)

rem Background mode with tray icon. For a console window: start.bat --console
if /i "%~1"=="--console" (
    ".venv\Scripts\python.exe" run_lolqpop.py --console
    pause
) else (
    start "" ".venv\Scripts\pythonw.exe" run_lolqpop.py
    echo LoLQPop laeuft jetzt im Hintergrund ^(Symbol unten rechts neben der Uhr^).
    timeout /t 4 >nul
)
