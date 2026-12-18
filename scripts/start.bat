@echo off
REM Windows: double-click or run from the project folder
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn backend.app:app --port 8000
