@echo off
chcp 65001 >nul
title QED Studio - Instalar Mathlib
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo Instalar a Mathlib mostrando tudo (10 a 40 minutos na primeira vez).
echo FECHE o QED Studio e o VS Code antes de continuar.
echo.
"%PY%" -X utf8 "%~dp0qed_mathlib.py" %*
echo.
pause
