@echo off
cd /d "%~dp0"
python tools\open_transition_test.py
if errorlevel 1 pause
