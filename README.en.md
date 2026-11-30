# qa-video — check a talking video before your agent hands it over

[Castellano](README.md) · **English**

## The problem

You record a tutorial in one go. You stumble, stop, and say the sentence again without
cutting: the good take is the second one, the first should go. You ask your coding agent
(Claude Code, Codex, Hermes…) to edit and deliver it, and you write in its instructions
"check for repeated takes before you show me the video". It agrees. And a false start
still slips through, or a stretch where the mic was muted, because "check" is advice and
nobody can review twenty minutes of audio by reading a file name.

## The solution

Two pieces:

| Piece | What it does |
|---|---|
| `revisar_video.py` | Transcribes the video with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (word timestamps), finds **candidate cuts** and measures the **audio**. Writes `VIDEO.revision.json` with `"ok": true` only if every candidate has a decision and the audio is fine. |
| `hooks/guard-video-revisado.mjs` | A pre-tool hook for the tool your agent uses to **deliver** files (send to the user, upload to Slack or Drive, publish…). It denies delivering a video whose `revision.json` is missing, not `ok`, or older than the video. |

Candidate cuts:

- **Repeated take** (`toma_repetida`): two 6-word windows almost equal (≥ 0.8) 2–120 s
  apart. `alta` (high) if the repeat comes within 15 s — almost always a false start;
  `media` (medium) beyond that — it may be an explanation you deliberately go back to.
- **Close repetition** (`repeticion_cercana`): 1–4-word n-grams repeated within 10 s, a
  sentence that restarts with the same first words, and words the ASR stretches over
  1.5 s (they tend to hide a repetition).
- **Truncated word** (`palabra_truncada`): "…" or a low-confidence last word glued to
  the next segment.
- **Non-vocal noise** (`ruido_no_vocal`): a throat clear or cough — a loud, noisy burst
  where the ASR heard no words.

Close repetitions, truncated words and noises are **confirmed** by re-transcribing a short
window around them without voice-activity filtering; what the long transcription
hallucinated doesn't survive.

Audio checks: voice in every 30 s window (mean above −45 dB, skipped with `--sin-voz`),
digital silences (−80 dB: 10 s or more blocks, 2–10 s is a pacing warning), and
integrated loudness and peak (informative).

Every candidate needs **a decision**, written by whoever reviews (you or the agent) in
`VIDEO.decisiones.json`:

```json
{"tomas": [
  {"t": 252.4, "veredicto": "cortada", "motivo": "false start, kept the 2nd take"},
  {"t": 1105.5, "veredicto": "no-es-toma", "motivo": "two different items in a list"}
]}
```

`veredicto` is `cortada` (cut) or `no-es-toma` (not a take); `motivo` (reason) is
mandatory. A decision matches a candidate within ±3 s. The usual fix is not a decision but
a cut: the report gives `corte_sugerido` (from the start of the first take to the start of
the second); cut in a gap between words and run the script again on the new render.

The code, messages and reports are in Spanish (the agent reads them and acts on them in any
language). Field names and flags are part of the interface and stay as they are. Speech can
be in any language whisper knows; repetition detection is tuned for Spanish and English.

## How it works

- **Python 3.9+** with `faster-whisper` and `numpy`, **ffmpeg/ffprobe**, and **Node 18+**
  for the hook. Whisper runs on CPU (`int8`); the `small` model takes about a quarter of
  the video's length on a laptop and downloads ~460 MB the first time.
- `revisar_video.py` writes next to the video: `VIDEO.whisper.json` (transcription cache,
  reused while it's newer than the video), `VIDEO.revision.json` and `VIDEO.revision.md`
  (readable report). Exit code 0 = OK, 1 = doesn't pass.
- The heavy audio analysis lives in `_dsp.py`, which runs with the Python that has
  `faster-whisper` (the clone's `.venv/` if it exists, or `QA_VIDEO_PYTHON`).
- **The hook reads every string in the tool call** (lists and nested objects included) and
  checks each one ending in `.mp4`, `.mov`, `.webm` or `.mkv`. A clip with no audio track
  goes through: there is no voice to review. `--campos files` limits where it looks.
- **Don't put the hook on the shell tool**: ffmpeg commands name videos without delivering
  them and it would block your edits.
- **A hook's own failure never blocks**: broken JSON or a crash means exit 0 and no opinion.
- Two answer shapes: Claude Code / Codex (`permissionDecision: "deny"` with the reason)
  and Hermes Agent (`{"action":"block"}`), detected from the JSON or forced with
  `--arnes claude|codex|hermes`. The tests cover both answer shapes, but with Codex and
  Hermes the hook **has not been tested in a real installation**.

## Installation

```bash
git clone https://github.com/AdriaMG98/qa-video ~/.qa-video
cd ~/.qa-video
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
bash pruebas/correr.sh | tail -1   # RESUMEN: 41/41
```

The tests don't need whisper; the venv is for real reviews. If you already have a Python
with `faster-whisper`, skip the venv and set `QA_VIDEO_PYTHON=/path/to/that/python`.

### Register the hook

Use the name of the tool your agent **delivers** files with. In Claude Code that can be
`SendUserFile`, or an MCP tool such as `mcp__slack__files_upload`; the matcher is a regex,
so `SendUserFile|mcp__slack__files_upload` covers both.

**Claude Code** — in `~/.claude/settings.json` (or a project's `.claude/settings.json`;
merge with your `hooks` block if you have one):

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

Restart the session and check with `/hooks` that it shows up.

**Codex CLI** (*not tested in a real installation*) — same block in `~/.codex/hooks.json`,
with the matcher of your delivery tool. Codex doesn't run a hook you haven't trusted, and doesn't tell you: open `/hooks` and
mark it as trusted (again after every change to `hooks.json`).

**Hermes Agent** (*not tested in a real installation*) — in the profile's `config.yaml`:

```yaml
hooks:
  pre_tool_call:
    - command: node /PATH/.qa-video/hooks/guard-video-revisado.mjs --arnes hermes --herramientas send_file
      timeout: 15
```

Replace `/PATH` with your home directory and `send_file` with your delivery tool. Hermes
asks you to approve shell hooks the first time.

**Any other harness** — if it can run a command before a tool call, give it Claude Code's
JSON on stdin (`{"tool_name", "tool_input", "cwd"}`); empty stdout means "let it through".

### Tell the agent

The hook is the brake; this line in `CLAUDE.md`, `AGENTS.md` or your agent's instructions
file is the habit:

```text
Before delivering a video with speech, run
`python3 ~/.qa-video/revisar_video.py VIDEO` and decide every candidate in
VIDEO.decisiones.json (a false start: cut the earlier take, keep the last one).
Re-run it on every new render until it says OK.
```

## Usage

```bash
python3 ~/.qa-video/revisar_video.py talk.mp4                # speech, language auto-detected
python3 ~/.qa-video/revisar_video.py talk.mp4 --idioma en    # force the language
python3 ~/.qa-video/revisar_video.py intro.mp4 --sin-voz     # motion graphics: no voice required
```

| Option | Purpose |
|---|---|
| `--idioma es\|en\|…\|auto` | Language of the speech (default `auto`). |
| `--modelo small` | faster-whisper model (`tiny`, `base`, `small`, `medium`, `large-v3`…). |
| `--whisper X.json` | Use an existing transcription (a list of segments with `words`). |
| `--sin-voz` | Don't require voice per window; silences and takes are still checked. |
| `--sin-deteccion-extra`, `--sin-audio` | Skip parts, for testing only: the result is never `ok`. |

## Demo

`bash demo/demo.sh` builds a video from a synthetic voice (`demo/voz-demo.ogg`, made with
Kokoro-82M) that has a false start on purpose, and runs the whole loop with real whisper:
delivery denied, review, cut where the report says, review again, delivery allowed. Real
output (`DENIEGA` = denies, `pasa` = goes through, `NO PASA` = doesn't pass; `<qa-video>`
stands for the clone's path):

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

The voice says "First we open the terminal and type the… First we open the terminal and
type the review command". The cut removes the first take; the second review finds nothing.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `QA_VIDEO_PYTHON` | the clone's `.venv/bin/python`, else the one running the script | Python with `faster-whisper` and `numpy`. |
| `QA_VIDEO_IDIOMA` | `auto` | Default for `--idioma`. |
| `QA_VIDEO_MODELO` | `small` | Default for `--modelo`. |
| `QA_VIDEO_HERRAMIENTAS` | (any) | Hook: only act on these tools, comma-separated (`--herramientas`). Useful when the matcher is broad. |
| `QA_VIDEO_CAMPOS` | (all) | Hook: only look at these `tool_input` fields (`--campos`). |
| `QA_VIDEO_EXTENSIONES` | `.mp4,.mov,.webm,.mkv` | Hook: what counts as a video (`--extensiones`). |

## Tests

`bash pruebas/correr.sh` runs 41 cases with python3, node and ffmpeg (no whisper): the
text detectors (false starts, restarts, truncations, rhetorical lists that must not fire,
Spanish and English), the full review on synthetic videos with a fake transcription
(decisions with and without a reason, digital silences, windows with no voice,
`--sin-voz`), and the hook (missing, stale and failing reviews, nested fields, tool and
field filters, silent clips, the Hermes answer, broken JSON).

## Check the installation

```bash
cd ~/.qa-video && bash pruebas/correr.sh | tail -1
# RESUMEN: 41/41

.venv/bin/python -c "import faster_whisper; print('faster-whisper OK')"
# faster-whisper OK

P='{"tool_name":"SendUserFile","tool_input":{"files":["/tmp/x.mp4"]},"cwd":"/tmp"}'
echo "$P" | node hooks/guard-video-revisado.mjs | grep -o '"permissionDecision":"[a-z]*"'
# "permissionDecision":"deny"
```

The last block shows that an unreviewed video is stopped. For the full loop with real
whisper, run `bash demo/demo.sh` (the first time it downloads the model).

Rather have your agent install it? A step-by-step guide for Claude Code, Codex and other agents is coming soon at [adriamartinez.es](https://adriamartinez.es).

## Known limits

- It only sees **spoken** repetitions. The same screen shown twice in silence goes unnoticed.
- Whisper can invent sentences in long silences; if a candidate falls in a quiet stretch,
  check it with `ffmpeg -af volumedetect`.
- The extra detection is heuristic, calibrated on a clean voice. With music or typing it
  can flag noises that aren't; decide as always: listen to the stretch.
- Frequent false positives: parallel lists ("it helps me write… it helps me configure…")
  and the same phrase in different steps ("now we go to the page…"). That's what
  `no-es-toma` is for — never mark it blind to get a pass.

## Uninstall

Remove the hook entry from your harness's settings and delete the folder:
`rm -r ~/.qa-video`. The `.whisper.json`, `.revision.*` and `.decisiones.json` files next
to your videos are yours to keep or delete.

## License

MIT. See [LICENSE](LICENSE). Made by Adrià Martínez. The demo voice was synthesized with
[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0).
