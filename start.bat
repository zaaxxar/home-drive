@echo off
rem Windows: double-click this to start the drive.
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed yet. Run this command, then start this file again:
  echo   winget install --id=astral-sh.uv -e
  pause
  exit /b 1
)
uv run --no-dev --locked run.py %*
pause
