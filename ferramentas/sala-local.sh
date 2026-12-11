#!/bin/sh
# QED Studio — teste da Sala neste computador
cd "$(dirname "$0")"
PY=python3
$PY qed_teste_sala.py --local "$@"
