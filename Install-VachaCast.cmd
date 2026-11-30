@echo off
cd /d "%~dp0"
if exist "artifacts\VachaCast-Setup\VachaCast-Setup.exe" (
  start "" "artifacts\VachaCast-Setup\VachaCast-Setup.exe"
  exit /b 0
)
if exist "release\0.5.1\VachaCast-Setup-0.4.2.exe" (
  start "" "release\0.5.1\VachaCast-Setup-0.4.2.exe"
  exit /b 0
)
echo VachaCast-Setup.exe is not available. See docs\BUILD.md.
pause
exit /b 1
