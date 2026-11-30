# qa-video — revisa un vídeo hablado antes de que tu agente lo entregue

**Castellano** · [English](README.en.md)

## El problema

Grabas un tutorial de una tirada. Te atrancas, paras y repites la frase sin cortar: la
toma buena es la segunda y la primera sobra. Le pides a tu agente de código (Claude Code,
Codex, Hermes…) que lo monte y te lo entregue, y en sus instrucciones escribes «revisa que
no haya tomas repetidas antes de enseñarme el vídeo». Dice que sí. Y aun así se cuela un
falso arranque, o un tramo con el micro mudo, porque «revisa» es un consejo y nadie revisa
veinte minutos de audio leyendo el nombre de un fichero.

## La solución

Dos piezas:

| Pieza | Qué hace |
|---|---|
| `revisar_video.py` | Transcribe el vídeo con [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (tiempos por palabra), busca **candidatas a corte** y mide el **audio**. Escribe `VIDEO.revision.json` con `"ok": true` solo si cada candidata tiene una decisión y el audio está bien. |
| `hooks/guard-video-revisado.mjs` | Hook previo a la herramienta con la que tu agente **entrega** ficheros (enviárselos al usuario, subirlos a Slack o Drive, publicar…). Deniega entregar un vídeo cuyo `revision.json` falta, no está `ok` o es anterior al vídeo. |

Candidatas a corte:

- **Toma repetida** (`toma_repetida`): dos ventanas de 6 palabras casi iguales (≥ 0,8) a
  2–120 s. `alta` si la repetición llega en ≤ 15 s (casi siempre un falso arranque);
  `media` si llega más tarde (puede ser una explicación que se retoma a propósito).
- **Repetición cercana** (`repeticion_cercana`): n-gramas de 1–4 palabras repetidos a
  menos de 10 s, frases que se reinician con las mismas primeras palabras y palabras que el
  ASR estira más de 1,5 s (suelen esconder una repetición).
- **Palabra truncada** (`palabra_truncada`): «…» o última palabra de segmento con poca
  confianza y pegada a lo siguiente.
- **Ruido no vocal** (`ruido_no_vocal`): carraspeo o tos; una ráfaga fuerte y ruidosa
  donde el ASR no oyó palabras.

Las repeticiones cercanas, truncadas y ruidos se **confirman** retranscribiendo una ventana
corta a su alrededor sin filtro de voz: lo que la transcripción larga alucinó no sobrevive.

Audio: voz en cada ventana de 30 s (media por encima de −45 dB; se salta con `--sin-voz`),
silencios digitales (−80 dB: 10 s o más bloquea; de 2 a 10 s es un aviso de ritmo), y
sonoridad integrada y pico (informativo).

Cada candidata necesita **una decisión**, que escribe quien revisa (tú o el agente) en
`VIDEO.decisiones.json`:

```json
{"tomas": [
  {"t": 252.4, "veredicto": "cortada", "motivo": "falso arranque, se dejó la 2.ª"},
  {"t": 1105.5, "veredicto": "no-es-toma", "motivo": "enumera dos cosas distintas"}
]}
```

`veredicto` es `cortada` o `no-es-toma`; `motivo` es obligatorio. Una decisión casa con una
candidata a ±3 s. Lo normal no es decidir sino cortar: el informe da `corte_sugerido`
(del arranque de la primera toma al de la segunda); se corta en un hueco entre palabras y
se vuelve a pasar el script sobre el render nuevo.

El código, los mensajes y los informes están en castellano. El habla puede ir en cualquier
idioma que conozca whisper; la detección de repeticiones está afinada para castellano e
inglés.

## Cómo funciona

- **Python 3.9+** con `faster-whisper` y `numpy`, **ffmpeg/ffprobe** y **Node 18+** para el
  hook. Whisper corre en CPU (`int8`); el modelo `small` tarda más o menos una cuarta parte
  de lo que dura el vídeo en un portátil y descarga ~460 MB la primera vez.
- `revisar_video.py` escribe junto al vídeo: `VIDEO.whisper.json` (caché de la
  transcripción, se reutiliza mientras sea más nueva que el vídeo), `VIDEO.revision.json` y
  `VIDEO.revision.md` (informe legible). Código de salida 0 = OK, 1 = no pasa.
- El análisis pesado del audio va en `_dsp.py`, que corre con el Python que tenga
  `faster-whisper` (el `.venv/` del clon si existe, o `QA_VIDEO_PYTHON`).
- **El hook lee todas las cadenas de la llamada** (también dentro de listas y objetos) y
  revisa cada una que acabe en `.mp4`, `.mov`, `.webm` o `.mkv`. Un clip sin pista de
  audio pasa: no hay voz que revisar. `--campos files` limita dónde mira.
- **No pongas el hook sobre la herramienta de shell**: los comandos de ffmpeg nombran vídeos
  sin entregarlos y te bloquearía el montaje.
- **Un fallo propio del hook nunca bloquea**: JSON roto o un error = sale 0 sin opinar.
- Dos formas de respuesta: Claude Code / Codex (`permissionDecision: "deny"` con el motivo)
  y Hermes Agent (`{"action":"block"}`), deducidas del JSON o forzadas con
  `--arnes claude|codex|hermes`. Las pruebas cubren las dos formas de respuesta, pero
  con Codex y Hermes el hook **no se ha probado en una instalación real**.

## Instalación

```bash
git clone https://github.com/AdriaMG98/qa-video ~/.qa-video
cd ~/.qa-video
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
bash pruebas/correr.sh | tail -1   # RESUMEN: 41/41
```

Las pruebas no necesitan whisper; el venv es para las revisiones de verdad. Si ya tienes un
Python con `faster-whisper`, sáltate el venv y exporta `QA_VIDEO_PYTHON=/ruta/a/ese/python`.

### Registrar el hook

Usa el nombre de la herramienta con la que tu agente **entrega** ficheros. En Claude Code
puede ser `SendUserFile` o una herramienta MCP como `mcp__slack__files_upload`; el matcher
es una regex, así que `SendUserFile|mcp__slack__files_upload` cubre las dos.

**Claude Code** — en `~/.claude/settings.json` (o el `.claude/settings.json` de un
proyecto; si ya tienes un bloque `hooks`, junta las listas):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "SendUserFile",
        "hooks": [{ "type": "command", "timeout": 15,
          "command": "node $HOME/.qa-video/hooks/guard-video-revisado.mjs" }]
      }
    ]
  }
}
```

Reinicia la sesión y comprueba con `/hooks` que aparece.

**Codex CLI** (*no probado en una instalación real*) — el mismo bloque en
`~/.codex/hooks.json`, con el matcher de tu herramienta de entrega. Codex no ejecuta un hook en el que no has confiado, y no avisa: abre `/hooks` y
márcalo como de confianza (otra vez tras cada cambio en `hooks.json`).

**Hermes Agent** (*no probado en una instalación real*) — en el `config.yaml` del perfil:

```yaml
hooks:
  pre_tool_call:
    - command: node /RUTA/.qa-video/hooks/guard-video-revisado.mjs --arnes hermes --herramientas send_file
      timeout: 15
```

Cambia `/RUTA` por tu carpeta personal y `send_file` por tu herramienta de entrega. Hermes
pide aprobar los hooks de shell la primera vez.

**Cualquier otro arnés** — si puede ejecutar un comando antes de una herramienta, pásale
por stdin el JSON de Claude Code (`{"tool_name", "tool_input", "cwd"}`); salida vacía
significa «déjalo pasar».

### Díselo al agente

El hook es el freno; esta línea en `CLAUDE.md`, `AGENTS.md` o el fichero de instrucciones
de tu agente es la costumbre:

```text
Antes de entregar un vídeo con voz, pasa
`python3 ~/.qa-video/revisar_video.py VIDEO` y decide cada candidata en
VIDEO.decisiones.json (falso arranque: corta la toma anterior, deja la última).
Vuelve a pasarlo en cada render nuevo hasta que dé OK.
```

## Uso

```bash
python3 ~/.qa-video/revisar_video.py charla.mp4                # con voz, idioma detectado
python3 ~/.qa-video/revisar_video.py charla.mp4 --idioma es    # fijar el idioma
python3 ~/.qa-video/revisar_video.py intro.mp4 --sin-voz       # motion graphics: sin exigir voz
```

| Opción | Para qué |
|---|---|
| `--idioma es\|en\|…\|auto` | Idioma del habla (por defecto `auto`). |
| `--modelo small` | Modelo de faster-whisper (`tiny`, `base`, `small`, `medium`, `large-v3`…). |
| `--whisper X.json` | Usar una transcripción ya hecha (lista de segmentos con `words`). |
| `--sin-voz` | No exige voz por ventana; silencios y tomas se siguen mirando. |
| `--sin-deteccion-extra`, `--sin-audio` | Saltar partes, solo para pruebas: el resultado nunca es `ok`. |

## Demostración

`bash demo/demo.sh` monta un vídeo con una voz sintética (`demo/voz-demo.ogg`, hecha con
Kokoro-82M) que lleva un falso arranque a propósito y recorre el ciclo entero con whisper de
verdad: entrega denegada, revisión, corte por donde dice el informe, nueva revisión y
entrega permitida. Salida real (`<qa-video>` es la ruta del clon):

```text
== 1. Entregar sin revisar

$ (el agente llama a SendUserFile con tutorial.mp4)
  → DENIEGA: [VÍDEO SIN REVISAR] tutorial.mp4: no hay tutorial.revision.json. Pasa `python3
    <qa-video>/revisar_video.py VIDEO`, decide cada candidata en VIDEO.decisiones.json (si es una
    toma falsa, la buena suele ser la ÚLTIMA: corta las anteriores), arregla los fallos de audio y
    vuelve a pasarlo hasta que dé OK.

== 2. Revisión

$ python3 revisar_video.py tutorial.mp4 --idioma es
  # Revisión de `tutorial.mp4`
  **NO PASA** · 0:17.4 · -23.4 LUFS · pico -3.9 dBFS
  ## Candidatas a corte (tomas, repeticiones, truncadas, ruidos): 1, 1 sin decidir
  - [alta] **0:04.9 → 0:08.3** · SIN DECIDIR
    - 1.ª: «Primero abrimos la terminal y escribimos el. Primero»
    - 2.ª: «Primero abrimos la terminal y escribimos el comando»
  ## Audio: 0 fallos
  ## Avisos (no bloquean): 0
  (código de salida: 1)

== 3. Cortar la toma falsa por donde dice el informe (0,3 s antes de cada arranque, en la pausa)

$ ffmpeg … quitar de 4.62 s a 8.0 s → tutorial-v2.mp4

$ python3 revisar_video.py tutorial-v2.mp4 --idioma es
  # Revisión de `tutorial-v2.mp4`
  **OK** · 0:14.0 · -23.4 LUFS · pico -3.8 dBFS
  ## Candidatas a corte (tomas, repeticiones, truncadas, ruidos): 0, 0 sin decidir
  ## Audio: 0 fallos
  ## Avisos (no bloquean): 0
  (código de salida: 0)

== 4. Entregar el vídeo revisado

$ (el agente llama a SendUserFile con tutorial-v2.mp4)
  → pasa
```

El corte quita la primera toma; la segunda revisión no encuentra nada.

## Variables de entorno

| Variable | Por defecto | Para qué |
|---|---|---|
| `QA_VIDEO_PYTHON` | el `.venv/bin/python` del clon o, si no, el que ejecuta el script | Python con `faster-whisper` y `numpy`. |
| `QA_VIDEO_IDIOMA` | `auto` | Valor por defecto de `--idioma`. |
| `QA_VIDEO_MODELO` | `small` | Valor por defecto de `--modelo`. |
| `QA_VIDEO_HERRAMIENTAS` | (cualquiera) | Hook: solo actúa con esas herramientas, separadas por comas (`--herramientas`). Útil si el matcher es amplio. |
| `QA_VIDEO_CAMPOS` | (todos) | Hook: solo mira esos campos de `tool_input` (`--campos`). |
| `QA_VIDEO_EXTENSIONES` | `.mp4,.mov,.webm,.mkv` | Hook: qué cuenta como vídeo (`--extensiones`). |

## Pruebas

`bash pruebas/correr.sh` corre 41 casos con python3, node y ffmpeg (sin whisper): los
detectores de texto (falsos arranques, reinicios, truncadas, listas retóricas que no deben
saltar, en castellano e inglés), la revisión entera sobre vídeos sintéticos con una
transcripción de mentira (decisiones con y sin motivo, silencios digitales, ventanas sin
voz, `--sin-voz`) y el hook (revisiones que faltan, viejas o que no pasan, campos anidados,
filtros por herramienta y campo, clips mudos, la respuesta de Hermes, JSON roto).

## Comprobar la instalación

```bash
cd ~/.qa-video && bash pruebas/correr.sh | tail -1
# RESUMEN: 41/41

.venv/bin/python -c "import faster_whisper; print('faster-whisper OK')"
# faster-whisper OK

P='{"tool_name":"SendUserFile","tool_input":{"files":["/tmp/x.mp4"]},"cwd":"/tmp"}'
echo "$P" | node hooks/guard-video-revisado.mjs | grep -o '"permissionDecision":"[a-z]*"'
# "permissionDecision":"deny"
```

El último bloque enseña que un vídeo sin revisar se para. Para el ciclo entero con whisper
de verdad, `bash demo/demo.sh` (la primera vez descarga el modelo).

¿Prefieres que lo instale tu agente? En [adriamartinez.es](https://adriamartinez.es) hay una guía paso a paso para Claude Code, Codex y otros agentes (próximamente).

## Límites conocidos

- Solo ve repeticiones **habladas**. La misma pantalla dos veces en silencio no la detecta.
- Whisper puede inventarse frases en silencios largos; si una candidata cae en un tramo
  mudo, compruébalo con `ffmpeg -af volumedetect`.
- La detección extra es heurística, calibrada con una voz limpia. Con música o teclado
  puede marcar ruidos que no lo son; se decide como siempre: escuchando el tramo.
- Falsos positivos frecuentes: listas paralelas («me ayuda a redactar… me ayuda a
  configurar…») y la misma frase en pasos distintos («ahora vamos a la página…»). Para eso
  está `no-es-toma`; nunca lo marques a ciegas para que pase.

## Desinstalar

Quita la entrada del hook de la configuración de tu arnés y borra la carpeta:
`rm -r ~/.qa-video`. Los `.whisper.json`, `.revision.*` y `.decisiones.json` junto a tus
vídeos son tuyos: guárdalos o bórralos.

## Licencia

MIT. Ver [LICENSE](LICENSE). Hecho por Adrià Martínez. La voz de la demo se sintetizó con
[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0).
