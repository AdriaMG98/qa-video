#!/usr/bin/env node
// guard-video-revisado — hook PreToolUse: no se entrega un vídeo que no ha pasado revisar_video.py.
//
// Se registra sobre la herramienta con la que el agente ENTREGA ficheros (la que tú elijas en el `matcher`:
// la de enviar ficheros al usuario, una de subir a Drive o Slack, una de publicar…). Mira todas las cadenas
// de `tool_input` (también dentro de listas y objetos) y, por cada una que acabe en .mp4/.mov/.webm/.mkv,
// exige al lado <base>.revision.json con "ok": true y más nuevo que el vídeo. Si falta, lo deniega con el motivo.
//
// No lo pongas sobre la herramienta de shell: ffmpeg y compañía nombran vídeos sin entregarlos y los bloquearía.
//
// Opciones (argumentos o variables de entorno):
//   --herramientas A,B   (QA_VIDEO_HERRAMIENTAS)  solo actúa con esas herramientas; por defecto, con la que llegue.
//   --campos a,b         (QA_VIDEO_CAMPOS)        solo mira esos campos de tool_input (p. ej. files); por defecto, todos.
//   --extensiones .mp4,… (QA_VIDEO_EXTENSIONES)   extensiones que cuentan como vídeo.
//   --arnes claude|codex|hermes                    forma de la respuesta; por defecto se deduce del JSON.
// Un clip sin pista de audio pasa sin revisión (no hay voz ni tomas que revisar).
// Un fallo propio del hook NUNCA bloquea: sale 0 sin opinar.
//
// Licencia MIT. Ver LICENSE.

import { readFileSync, statSync, existsSync } from "node:fs";
import { resolve, extname, dirname, basename, join } from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";

const arg = (nombre) => {
  const i = process.argv.indexOf(nombre);
  return i >= 0 ? String(process.argv[i + 1] || "") : "";
};
const lista = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);

const HERRAMIENTAS = lista(arg("--herramientas") || process.env.QA_VIDEO_HERRAMIENTAS || "");
const CAMPOS = lista(arg("--campos") || process.env.QA_VIDEO_CAMPOS || "");
const VIDEO = new Set(
  lista(arg("--extensiones") || process.env.QA_VIDEO_EXTENSIONES || ".mp4,.mov,.webm,.mkv")
    .map((e) => (e.startsWith(".") ? e : "." + e).toLowerCase()),
);
const SCRIPT = join(dirname(dirname(fileURLToPath(import.meta.url))), "revisar_video.py");

const leerStdin = async () => {
  let d = "";
  for await (const t of process.stdin) d += t;
  return d;
};

// Todas las cadenas de tool_input que nombran un vídeo (también "a.mp4 b.mp4" en una sola cadena).
const videosDe = (x, out = []) => {
  if (typeof x === "string") {
    for (const trozo of x.split(/\s+/)) {
      const t = trozo.replace(/^["'`(]+|["'`,;:.)]+$/g, "");
      if (t && VIDEO.has(extname(t).toLowerCase())) out.push(t);
    }
  } else if (Array.isArray(x)) {
    for (const v of x) videosDe(v, out);
  } else if (x && typeof x === "object") {
    for (const v of Object.values(x)) videosDe(v, out);
  }
  return out;
};

const sinAudio = (v) => {
  try {
    const a = execFileSync("ffprobe", ["-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
      "-of", "csv=p=0", v], { encoding: "utf8", timeout: 10000 });
    return a.trim() === "";
  } catch {
    return false; // sin ffprobe o fichero raro: se revisa como cualquier otro
  }
};

const arnes = (ev) => {
  const f = arg("--arnes").toLowerCase();
  if (["claude", "codex", "hermes"].includes(f)) return f;
  if (ev.hook_event_name === "pre_tool_call" || "profile" in ev) return "hermes";
  return "claude";
};

try {
  const ev = JSON.parse((await leerStdin()) || "{}");
  if (HERRAMIENTAS.length && !HERRAMIENTAS.includes(ev.tool_name)) process.exit(0);
  const cwd = ev.cwd || process.cwd();
  const fallos = [];
  const inp = ev.tool_input || {};
  const mirar = CAMPOS.length ? CAMPOS.map((c) => inp[c]) : inp;
  for (const f of [...new Set(videosDe(mirar))]) {
    const v = resolve(cwd, f.replace(/^~(?=\/)/, process.env.HOME || "~"));
    if (existsSync(v) && sinAudio(v)) continue;
    const rev = v.slice(0, -extname(v).length) + ".revision.json";
    if (!existsSync(rev)) { fallos.push(`${f}: no hay ${basename(rev)}`); continue; }
    let r;
    try { r = JSON.parse(readFileSync(rev, "utf8")); } catch { fallos.push(`${f}: ${basename(rev)} ilegible`); continue; }
    if (existsSync(v) && statSync(rev).mtimeMs < statSync(v).mtimeMs) {
      fallos.push(`${f}: la revisión es anterior al último render`);
      continue;
    }
    if (r.ok !== true) {
      fallos.push(`${f}: la revisión NO PASA (${r.tomas_sin_decidir ?? "?"} candidatas sin decidir, ` +
        `${(r.fallos_audio || []).length} fallos de audio)`);
    }
  }
  if (fallos.length) {
    const motivo = "[VÍDEO SIN REVISAR] " + fallos.join(" · ") +
      `. Pasa \`python3 ${SCRIPT} VIDEO\`, decide cada candidata en VIDEO.decisiones.json ` +
      "(si es una toma falsa, la buena suele ser la ÚLTIMA: corta las anteriores), arregla los fallos de audio " +
      "y vuelve a pasarlo hasta que dé OK.";
    if (arnes(ev) === "hermes") {
      console.log(JSON.stringify({ action: "block", message: motivo }));
    } else {
      console.log(JSON.stringify({
        hookSpecificOutput: { hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: motivo },
      }));
    }
  }
} catch {
  // Un guardia roto no debe estorbar: silencio.
}
