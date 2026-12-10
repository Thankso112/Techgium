@echo off
setlocal
cd /d "%~dp0backend"
if not exist ".env" (echo Missing backend\.env & pause & exit /b 1)
if not exist ".venv\Scripts\python.exe" (
  echo Creating backend virtual environment...
  py -3.12 -m venv .venv
)
call ".venv\Scripts\activate.bat"
python -m pip install -e .
python -m uvicorn contextforge.api.app:app --host 127.0.0.1 --port 8000 --reload --env-file .env
