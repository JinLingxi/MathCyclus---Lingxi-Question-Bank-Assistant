@echo off
setlocal EnableExtensions DisableDelayedExpansion
title MathCyclus Question Bank

if exist "%~dp0.venv\Scripts\python.exe" goto :venv
where py.exe >nul 2>&1
if errorlevel 1 goto :path
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 goto :launcher

:path
python "%~dpn0.py" %*
goto :finish

:venv
"%~dp0.venv\Scripts\python.exe" "%~dpn0.py" %*
goto :finish

:launcher
py -3 "%~dpn0.py" %*

:finish
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%
