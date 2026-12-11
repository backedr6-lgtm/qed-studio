#!/bin/sh
# QED Studio — teste da Sala entre dois computadores (professor)
cd "$(dirname "$0")"
PY=python3
echo "Lado do PROFESSOR: este computador mostra um código; rode sala-aluno.sh no outro computador (mesma rede)."
$PY qed_teste_sala.py --professor --abrir "$@"
