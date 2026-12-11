@echo off
chcp 65001 >nul
title QED Studio - Teste da Sala - PROFESSOR
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo TESTE ENTRE DOIS COMPUTADORES - lado do PROFESSOR
echo Este computador abre uma sala de teste e mostra um CODIGO.
echo No outro computador (mesma rede Wi-Fi), rode Sala-Aluno.bat e digite o codigo.
echo Se o Windows perguntar sobre o Firewall, marque "Redes privadas" e permita.
echo.
"%PY%" -X utf8 "%~dp0qed_teste_sala.py" --professor --abrir %*
echo.
pause
