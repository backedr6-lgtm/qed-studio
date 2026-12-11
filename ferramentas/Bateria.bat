@echo off
chcp 65001 >nul
title QED Studio - Bateria completa de testes
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo Bateria completa de testes do QED Studio (10 a 25 minutos). Nao feche esta janela.
echo Uma janela do QED Studio pode abrir sozinha por alguns segundos: e o teste da janela propria.
echo.
"%PY%" -X utf8 "%~dp0qed_bateria.py" %*
echo.
echo Envie ao desenvolvedor o arquivo .zip indicado acima (fica nesta pasta).
pause
