@echo off
cd /d "%~dp0"
echo Starting Emergency Forwarder Dashboard on http://127.0.0.1:8787 ...
python dashboard.py
pause
