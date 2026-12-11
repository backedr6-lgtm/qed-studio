@echo off
chcp 65001 >nul
title QED Studio - Teste da Sala de Aula
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo Teste da Sala de Aula neste computador (cerca de 2 minutos).
echo.
"%PY%" -X utf8 "%~dp0qed_teste_sala.py" --local %*
echo.
pause
