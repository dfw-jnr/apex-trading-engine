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
start "" http://127.0.0.1:8000
.venv\Scripts\apex serve
pause
