@echo off
setlocal EnableDelayedExpansion
REM One-click start for Windows: creates a virtual environment on first run, then starts APEX.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add Python to PATH". & pause & exit /b 1)
if not exist .venv (
  echo First run: setting up, this takes a minute...
  REM MetaTrader 5's Python package supports Python 3.10 to 3.14, so prefer one of those if installed.
  set "PYLAUNCH=python"
  for %%v in (3.13 3.12 3.14 3.11) do (
    if "!PYLAUNCH!"=="python" py -%%v -c "1" >nul 2>nul && set "PYLAUNCH=py -%%v"
  )
  echo Using !PYLAUNCH!
  !PYLAUNCH! -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\pip install -e . || (pause & exit /b 1)
)
if not exist .env if exist .env.example copy .env.example .env >nul
REM MetaTrader 5 prices and trading need the MetaTrader5 package (Windows only). Install it if missing.
.venv\Scripts\python -c "import MetaTrader5" 2>nul || .venv\Scripts\pip install -q "MetaTrader5>=5.0.45" || echo MetaTrader5 package could not be installed ^(it needs Python 3.10 to 3.14^). APEX will use other data sources.
REM The learning model and the AI analyst need these. Install them if missing.
.venv\Scripts\python -c "import sklearn, anthropic" 2>nul || .venv\Scripts\pip install -q "scikit-learn>=1.5" "anthropic>=2.0"
start "" http://127.0.0.1:8000
.venv\Scripts\apex serve
pause
