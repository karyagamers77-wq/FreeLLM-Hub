@echo off
setlocal
cd /d "%~dp0"
if not exist .venv (echo Run install.bat first. & exit /b 1)
where npm >nul 2>nul || (echo Install Node.js first. & exit /b 1)
call npm install -g opencode-ai cline || exit /b 1
.venv\Scripts\python -m pip install -q uv || exit /b 1
.venv\Scripts\python -m uv tool install --python 3.12 aider-chat || exit /b 1
.venv\Scripts\python -m uv tool update-shell
echo.
echo Installed OpenCode, Cline and Aider. Close this window, then run start.bat
