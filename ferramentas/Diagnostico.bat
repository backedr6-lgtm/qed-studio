@echo off
chcp 65001 >nul
title QED Studio - Diagnostico
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo Rodando o diagnostico do QED Studio. Isso leva de 1 a 5 minutos. Nao feche esta janela.
echo.
"%PY%" -X utf8 "%~dp0qed_diagnostico.py" %*
echo.
echo O relatorio (qed-relatorio-windows.md) foi gravado nesta pasta. Envie-o ao desenvolvedor.
pause
