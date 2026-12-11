@echo off
chcp 65001 >nul
title QED Studio - Verificacao visual
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo Rodando a verificacao visual do QED Studio (usa o Edge/Chrome sem abrir janela). Leva alguns minutos.
echo.
"%PY%" -X utf8 "%~dp0qed_visual.py" %*
echo.
echo Envie o arquivo qed-visual-windows.zip (criado nesta pasta) ao desenvolvedor.
pause
