@echo off
rem Start MotorHub from source (Windows): the app window with the dashboard. Uses .\venv if there is one.
cd /d "%~dp0"
set PY=pythonw
if exist venv\Scripts\pythonw.exe set PY=venv\Scripts\pythonw.exe
start "" "%PY%" bin\motortown.py %*
