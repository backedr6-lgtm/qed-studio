#!/bin/sh
# QED Studio — teste da Sala entre dois computadores (aluno)
cd "$(dirname "$0")"
PY=python3
printf "Digite o código da aula de teste: "
read CODIGO
$PY qed_teste_sala.py --aluno "$CODIGO" "$@"
