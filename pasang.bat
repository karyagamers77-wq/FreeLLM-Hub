@echo off
set "FREELLM_DIR=%~dp0."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
pause
