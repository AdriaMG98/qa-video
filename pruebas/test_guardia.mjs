#!/usr/bin/env node
// Pruebas de hooks/guard-video-revisado.mjs: le da el JSON que mandaría el arnés y mira qué contesta.
// Uso: node test_guardia.mjs   (necesita ffmpeg para el caso del clip mudo)
import { spawnSync, execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync, utimesSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HOOK = join(dirname(dirname(fileURLToPath(import.meta.url))), "hooks", "guard-video-revisado.mjs");
const d = mkdtempSync(join(tmpdir(), "qa-video-guardia-"));
const casos = [];
const caso = (nombre, cond) => { casos.push(!!cond); console.log((cond ? "ok   " : "FALLA ") + nombre); };

const hook = (ev, args = [], env = {}) => {
  const r = spawnSync("node", [HOOK, ...args], { input: typeof ev === "string" ? ev : JSON.stringify(ev),
    encoding: "utf8", env: { ...process.env, QA_VIDEO_HERRAMIENTAS: "", QA_VIDEO_CAMPOS: "", ...env } });
  return { code: r.status, out: r.stdout.trim() };
};
const deniega = (r) => r.out.includes('"permissionDecision":"deny"');
const envio = (files, extra = {}) => ({ tool_name: "SendUserFile", tool_input: { files, ...extra }, cwd: d });

// Vídeos con pista de audio (el guardia los revisa) y uno sin audio.
execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-f", "lavfi", "-i",
  "color=s=64x64:d=1", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", join(d, "a.mp4")]);
for (const n of ["b.mp4", "c.mp4", "d.mov", "E.MP4"]) execFileSync("cp", [join(d, "a.mp4"), join(d, n)]);
execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:d=1", "-c:v", "libx264",
  "-pix_fmt", "yuv420p", join(d, "mudo.mp4")]);
const viejo = (f) => utimesSync(f, new Date(Date.now() - 60000), new Date(Date.now() - 60000));

caso("un fichero que no es vídeo pasa", hook(envio(["informe.pdf"])).out === "");
const r1 = hook(envio(["a.mp4"]));
caso("vídeo sin .revision.json: deniega", deniega(r1) && r1.out.includes("no hay a.revision.json"));
caso("el motivo dice cómo arreglarlo", r1.out.includes("revisar_video.py"));

writeFileSync(join(d, "b.revision.json"), JSON.stringify({ ok: true }));
viejo(join(d, "b.revision.json"));
caso("revisión OK pero anterior al vídeo: deniega", hook(envio(["b.mp4"])).out.includes("anterior al último render"));

writeFileSync(join(d, "c.revision.json"), JSON.stringify({ ok: false, tomas_sin_decidir: 2, fallos_audio: ["x"] }));
const r2 = hook(envio(["c.mp4"]));
caso("revisión que no pasa: deniega con el recuento", deniega(r2) && r2.out.includes("2 candidatas sin decidir"));

writeFileSync(join(d, "a.revision.json"), JSON.stringify({ ok: true }));
caso("revisión OK y más nueva que el vídeo: pasa", hook(envio(["a.mp4"])).out === "");
caso("ruta absoluta y extensión en mayúsculas", hook(envio([join(d, "E.MP4")])).out.includes("no hay E.revision.json"));
caso("vídeo sin pista de audio: pasa sin revisión", hook(envio(["mudo.mp4"])).out === "");
caso("busca en cualquier campo, también anidado",
  deniega(hook({ tool_name: "upload", tool_input: { adjuntos: [{ ruta: "d.mov" }] }, cwd: d })));
caso("y dentro de una cadena con más texto", deniega(hook({ tool_name: "slack_send",
  tool_input: { text: "Aquí va el vídeo: d.mov." }, cwd: d })));
caso("--campos limita dónde mira", hook(envio(["a.mp4"], { caption: "antes era d.mov" }), ["--campos", "files"]).out === "");
caso("--herramientas: otra herramienta pasa", hook({ tool_name: "Write", tool_input: { file_path: "d.mov" }, cwd: d },
  ["--herramientas", "SendUserFile"]).out === "");
caso("QA_VIDEO_HERRAMIENTAS: la herramienta indicada sí se revisa",
  deniega(hook(envio(["d.mov"]), [], { QA_VIDEO_HERRAMIENTAS: "SendUserFile,upload" })));
caso("--extensiones: .mov deja de contar como vídeo", hook(envio(["d.mov"]), ["--extensiones", ".mp4"]).out === "");
const h = hook({ hook_event_name: "pre_tool_call", tool_name: "send_file", tool_input: { path: "d.mov" }, cwd: d });
caso("Hermes: contesta {action: block}", JSON.parse(h.out || "{}").action === "block");
const roto = hook("esto no es json");
caso("JSON roto: sale 0 sin opinar", roto.code === 0 && roto.out === "");

rmSync(d, { recursive: true, force: true });
const bien = casos.filter(Boolean).length;
console.log(`guardia: ${bien}/${casos.length}`);
process.exit(bien === casos.length ? 0 : 1);
