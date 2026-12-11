@echo off
rem Double-click on Windows: opens Mewlith Doctor, a simple page in your browser that checks Mewlith and fixes problems for you.
rem It only listens on this computer (127.0.0.1), changes nothing until you press Fix it, and never reads or sends your keys.
setlocal EnableExtensions
title Mewlith Doctor
set "HERE=%~dp0"
set "BASE=https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor"
set "SCRIPT=%HERE%mewlith_doctor.py"
set "PY="

if exist "%SCRIPT%" goto havescript
set "SCRIPT=%TEMP%\mewlith-doctor\mewlith_doctor.py"
if not exist "%TEMP%\mewlith-doctor" mkdir "%TEMP%\mewlith-doctor"
echo Getting the latest Mewlith Doctor...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -Uri '%BASE%/mewlith_doctor.py' -OutFile '%SCRIPT%' } catch { exit 1 }"
if errorlevel 1 goto nodownload

:havescript
call :trypy py -3
if defined PY goto run
call :trypy python
if defined PY goto run
call :trypy python3
if defined PY goto run
call :trypy "%LOCALAPPDATA%\mewlith\venv\Scripts\python.exe"
if defined PY goto run
call :trypy "%LOCALAPPDATA%\automoto-ai\venv\Scripts\python.exe"
if defined PY goto run
call :trypy "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PY goto run
goto nopython

:run
echo Opening Mewlith Doctor in your browser. Keep this window open while you use it.
%PY% "%SCRIPT%" --ui
if errorlevel 1 (
  echo.
  echo Something went wrong. Press any key to close this window.
  pause >nul
)
exit /b 0

:nopython
echo.
echo Mewlith Doctor needs Python (a free program) for its simple page, and this computer does not have it yet.
echo.
where winget >nul 2>nul
if errorlevel 1 goto nowinget
echo   Y = install Python from Microsoft's official list (winget), then open this again
echo   N = do the basic text check instead
choice /c YN /n /m "Your choice (Y or N): "
if errorlevel 2 goto textmode
winget install --id Python.Python.3.12 --exact --silent --accept-source-agreements --accept-package-agreements
echo.
echo Done. Close this window, then double-click Mewlith Doctor again.
pause
exit /b 0

:nowinget
echo Install Python from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then double-click Mewlith Doctor again.
echo.
echo Press any key to run the basic text check instead.
pause >nul

:textmode
if exist "%HERE%mewlith-doctor.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%mewlith-doctor.ps1" -Json "%USERPROFILE%\mewlith-doctor-report.json"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$f=Join-Path $env:TEMP 'mewlith-doctor.ps1'; Invoke-WebRequest -UseBasicParsing -Uri '%BASE%/mewlith-doctor.ps1' -OutFile $f; & $f -Json (Join-Path $HOME 'mewlith-doctor-report.json')"
)
echo.
echo Press any key to close.
pause >nul
exit /b 0

:nodownload
echo.
echo Could not download Mewlith Doctor. Check your internet connection and try again.
pause
exit /b 1

:trypy
rem usage: call :trypy <python command...>  - sets PY if it is Python 3.8 or newer
set "CAND=%*"
%CAND% -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=%CAND%"
exit /b 0
