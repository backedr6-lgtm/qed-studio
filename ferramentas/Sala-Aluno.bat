@echo off
chcp 65001 >nul
title QED Studio - Teste da Sala - ALUNO
set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" set "PY=%ProgramFiles%\QED Studio\runtime\python.exe"
if not exist "%PY%" set "PY=python"
echo TESTE ENTRE DOIS COMPUTADORES - lado do ALUNO
echo Rode Sala-Professor.bat no outro computador antes e veja o codigo que ele mostra.
echo.
set /p CODIGO=Digite o codigo da aula de teste: 
"%PY%" -X utf8 "%~dp0qed_teste_sala.py" --aluno "%CODIGO%" %*
echo.
pause
