#!/bin/sh
# QED Studio — bateria completa de testes
cd "$(dirname "$0")"
PY=python3
echo "Bateria completa de testes do QED Studio (10 a 25 minutos)."
$PY qed_bateria.py "$@"
