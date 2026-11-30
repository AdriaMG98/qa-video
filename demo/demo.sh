#!/usr/bin/env bash
# Demo de qa-video de punta a punta, con whisper de verdad:
#   1. el agente intenta entregar un vídeo sin revisar y el guardia lo para;
#   2. revisar_video.py encuentra el falso arranque y propone el corte;
#   3. se corta con ffmpeg por donde dice el informe y se vuelve a revisar: OK;
#   4. el guardia deja pasar el vídeo cortado.
# La voz (demo/voz-demo.ogg) es sintética (Kokoro-82M, Apache-2.0) y lleva una toma falsa a propósito.
# Necesita python3, node, ffmpeg y faster-whisper instalado en .venv/ (o QA_VIDEO_PYTHON), como dice el README.
# La primera vez whisper descarga el modelo «small» (~460 MB).
set -euo pipefail
AQUI=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
cd "$T"

intenta_entregar() {
  echo "\$ (el agente llama a SendUserFile con $1)"
  printf '{"tool_name":"SendUserFile","tool_input":{"files":["%s"]},"cwd":"%s"}' "$1" "$T" \
    | node "$AQUI/hooks/guard-video-revisado.mjs" \
    | AQUI="$AQUI" python3 -c 'import json,os,sys,textwrap
d=sys.stdin.read().strip()
if not d: print("  → pasa")
else:
  m=json.loads(d)["hookSpecificOutput"]["permissionDecisionReason"].replace(os.environ["AQUI"], "<qa-video>")
  print(textwrap.fill("  → DENIEGA: " + m, 100, subsequent_indent="    ", break_on_hyphens=False))'
}

revisar() {
  echo "\$ python3 revisar_video.py $1 --idioma es"
  set +e
  python3 "$AQUI/revisar_video.py" "$1" --idioma es 2>"$T/err" | grep -vE '^(«alta»|$)' | sed 's/^/  /'
  echo "  (código de salida: ${PIPESTATUS[0]})"
  set -e
  if [ ! -f "${1%.*}.revision.json" ]; then
    echo "revisar_video.py falló:" >&2
    tail -5 "$T/err" >&2
    exit 1
  fi
}

DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$AQUI/demo/voz-demo.ogg")
ffmpeg -v error -f lavfi -i color=c=0x202020:s=640x360:r=25 -i "$AQUI/demo/voz-demo.ogg" \
  -t "$DUR" -c:v libx264 -pix_fmt yuv420p -c:a aac tutorial.mp4

echo "== 1. Entregar sin revisar"
echo
intenta_entregar tutorial.mp4
echo
echo "== 2. Revisión"
echo
revisar tutorial.mp4
echo
echo "== 3. Cortar la toma falsa por donde dice el informe (0,3 s antes de cada arranque, en la pausa)"
echo
read -r A B < <(python3 -c 'import json
c=json.load(open("tutorial.revision.json"))["tomas_candidatas"][0]["corte_sugerido"]
print(round(c[0]-0.3,2), round(c[1]-0.3,2))')
echo "\$ ffmpeg … quitar de $A s a $B s → tutorial-v2.mp4"
ffmpeg -v error -i tutorial.mp4 -filter_complex \
  "[0:v]trim=0:$A,setpts=PTS-STARTPTS[v0];[0:a]atrim=0:$A,asetpts=PTS-STARTPTS[a0];\
[0:v]trim=start=$B,setpts=PTS-STARTPTS[v1];[0:a]atrim=start=$B,asetpts=PTS-STARTPTS[a1];\
[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]" -map "[v]" -map "[a]" -c:v libx264 -pix_fmt yuv420p -c:a aac \
  tutorial-v2.mp4
echo
revisar tutorial-v2.mp4
echo
echo "== 4. Entregar el vídeo revisado"
echo
intenta_entregar tutorial-v2.mp4
