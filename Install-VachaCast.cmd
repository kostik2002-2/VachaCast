@echo off
cd /d "%~dp0"
if not exist "artifacts\VachaCast-Setup\VachaCast-Setup.exe" (
  echo VachaCast-Setup.exe is not built. See docs\INSTALLER.md.
  pause
  exit /b 1
)
start "" "artifacts\VachaCast-Setup\VachaCast-Setup.exe"
