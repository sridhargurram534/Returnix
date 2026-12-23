@echo off
cd /d "%~dp0"
setlocal
echo Starting ShelfSense Python API on port 5000...
start "ShelfSense API" cmd /k "cd /d %~dp0 && python app.py"
timeout /t 2 /nobreak >nul
echo Starting ShelfSense frontend...
npm.cmd run dev
