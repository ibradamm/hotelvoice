@echo off
rem Installe HotelVoice AI : trouve ou installe Python 3.12, puis lance scripts\installer.py
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
call :chercher
if defined PY goto lancer
echo Python 3.12 est absent de ce PC.
where winget >nul 2>&1
if errorlevel 1 goto manuel
if /i "%~1"=="--auto" goto python
set /p REPONSE="L'installer avec winget, le gestionnaire de Windows ? (O/N) "
if /i not "%REPONSE:~0,1%"=="O" goto manuel
:python
winget install --id Python.Python.3.12 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements
call :chercher
if defined PY goto lancer
:manuel
echo Installez Python 3.12 depuis https://www.python.org/downloads/release/python-31210/
echo (fichier "Windows installer (64-bit)"), puis relancez installer.bat.
set CODE=1
goto fin

:lancer
%PY% scripts\installer.py %*
set CODE=%ERRORLEVEL%

:fin
if /i not "%~1"=="--auto" pause
exit /b %CODE%

:chercher
set "PY="
py -3.12 -c "" >nul 2>&1
if not errorlevel 1 set "PY=py -3.12"
if defined PY exit /b
for %%D in ("%LOCALAPPDATA%\Programs\Python\Python312" "%ProgramFiles%\Python312") do if exist "%%~D\python.exe" set PY="%%~D\python.exe"
exit /b
