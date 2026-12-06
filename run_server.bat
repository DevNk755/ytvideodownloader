@echo off
cd /d "%~dp0"
echo Starting OmniFetch Django Video Downloader...
echo Open http://127.0.0.1:8000 in your browser.
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
pause
