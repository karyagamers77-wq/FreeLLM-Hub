@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" || (echo Install Python 3.10 or newer from python.org first. & exit /b 1)
if not exist .venv %PY% -m venv .venv || exit /b 1
.venv\Scripts\python -m pip install -q -r requirements.txt || exit /b 1
where npm >nul 2>nul
if errorlevel 1 (
  if not exist dashboard\dist\index.html (echo Install Node.js 20.19 or newer from nodejs.org, then run install.bat again. & exit /b 1)
) else (
  pushd dashboard
  call npm ci --no-fund --no-audit || (popd & exit /b 1)
  call npm run build || (popd & exit /b 1)
  popd
)
if not exist .env copy .env.example .env >nul
echo.
echo Installed. Put at least one API key in .env, then run start.bat
