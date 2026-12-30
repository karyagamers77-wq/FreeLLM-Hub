@echo off
cd /d "%~dp0"
if not exist .venv (echo Run install.bat first. ^& pause ^& exit /b 1)
.venv\Scripts\python -m hub diagnose
pause
