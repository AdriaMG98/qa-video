#!/usr/bin/env bash
# Corre las tres baterías (no hace falta whisper: solo python3, node y ffmpeg) y da un resumen.
cd "$(dirname "$0")" || exit 1
total=0; bien=0; salida=0
for t in "python3 -B test_detectores.py" "python3 -B test_revision.py" "node test_guardia.mjs"; do
  out=$($t 2>&1) || salida=1
  echo "$out" | grep -v '^ok ' || true
  r=$(echo "$out" | tail -1 | grep -oE '[0-9]+/[0-9]+$')
  bien=$((bien + ${r%/*})); total=$((total + ${r#*/}))
done
echo "RESUMEN: $bien/$total"
exit $salida
