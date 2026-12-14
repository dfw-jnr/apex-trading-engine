@echo off
REM One-click start for Windows: creates a virtual environment on first run, then starts APEX.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add Python to PATH". & pause & exit /b 1)
if not exist .venv (
  echo First run: setting up, this takes a minute...
  python -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\pip install -e . || (pause & exit /b 1)
)
if not exist .env if exist .env.example copy .env.example .env >nul
REM MetaTrader 5 prices and trading need the MetaTrader5 package (Windows only). Install it if missing.
.venv\Scripts\python -c "import MetaTrader5" 2>nul || .venv\Scripts\pip install -q "MetaTrader5>=5.0.45" || echo MetaTrader5 package could not be installed. APEX will use other data sources.
start "" http://127.0.0.1:8000
.venv\Scripts\apex serve
pause
