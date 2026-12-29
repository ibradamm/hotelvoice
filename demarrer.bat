@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe goto absent
if not exist node_modules\n8n goto absent
if not exist .env goto absent
if not exist .n8n-data goto absent
.venv\Scripts\python scripts\demarrer.py
pause
exit /b
:absent
echo L'application n'est pas encore installee. Lancez d'abord installer.bat
pause
