#!/usr/bin/env python3
"""qa-video: control de calidad de un vídeo hablado ANTES de enseñarlo o publicarlo.

Por qué existe: al grabar, quien habla se atranca y repite la frase sin cortar; la toma buena suele ser la última.
Una regla escrita («revisa las tomas antes de entregar») se olvida; este script la vuelve mecánica: transcribe,
busca frases que se repiten cerca y obliga a decidir cada candidata, y mide el audio (voz presente, silencios).

Uso:
  revisar_video.py VIDEO.mp4 [--idioma es|en|auto] [--modelo small] [--whisper X.json] [--sin-voz]
Escribe junto al vídeo:
  VIDEO.whisper.json    transcripción con tiempos por palabra (se reutiliza si es más nueva que el vídeo)
  VIDEO.revision.json   resultado; "ok": true solo si TODO pasa
  VIDEO.revision.md     informe legible
Decisiones (las escribe quien revisa, no el script): VIDEO.decisiones.json
  {"tomas": [{"t": 252.7, "veredicto": "cortada|no-es-toma", "motivo": "..."}]}
Cada candidata (toma repetida, repetición cercana, palabra truncada, ruido no vocal) necesita una decisión a ±3 s; si no, ok = false.
Detección extra (_dsp.py, necesita numpy + faster-whisper): carraspeos/tos sin palabras, n-gramas repetidos a <10 s,
frases que se reinician y palabras truncadas. Cada candidata se confirma retranscribiendo una ventana corta sin VAD.
El hook hooks/guard-video-revisado.mjs no deja entregar el vídeo sin un revision.json ok y más nuevo que el vídeo.
Salida: código 0 si ok, 1 si no.

Variables de entorno: QA_VIDEO_PYTHON (python con faster-whisper y numpy; por defecto, el de .venv/ junto a este
script si existe y, si no, el que lo ejecuta),
QA_VIDEO_IDIOMA (por defecto «auto») y QA_VIDEO_MODELO (por defecto «small»).
Licencia MIT. Ver LICENSE.
"""
import argparse, json, os, re, shutil, subprocess, sys, unicodedata
from difflib import SequenceMatcher

_VENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "python")
WHISPER_PY = os.environ.get("QA_VIDEO_PYTHON") or (_VENV if os.path.exists(_VENV) else sys.executable)
NICE = ["nice"] if shutil.which("nice") else []
VENTANA = 6          # palabras por ventana de comparación
SIMILITUD = 0.8      # SequenceMatcher sobre listas de palabras normalizadas
DIST_MIN, DIST_MAX = 2.0, 120.0   # segundos entre el inicio de las dos ventanas
HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_dsp.py")
PALABRA_LARGA = 1.5   # s: una palabra que dura más es el ASR tragándose varias cosas (suele esconder una repetición)
VACIAS = set("""a al algo ante aqui asi como con de del el ella ellos en entonces es esa ese eso esta este esto
estos ha hay he la las le les lo los mas me mi muy no nos o os para pero por pues que se si sin su sus te
tu un una unos uno va vale vamos y ya yo bien bueno vais vas voy ir""".split()) | set("""
the and to of it is in on at for with that this you we they he she i me my our your be are was were have has
do does did not can will just now then there here what so but or if as an by from okay ok right well let lets
go going gonna get got like um uh""".split())   # inglés: mismas funciones, para vídeos en inglés


def norm(p):
    p = unicodedata.normalize("NFD", p.lower())
    p = "".join(c for c in p if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", p)


def transcribir(video, salida, modelo, idioma):
    lang = None if idioma in ("", "auto") else idioma
    codigo = f"""
import json,sys
from faster_whisper import WhisperModel
m=WhisperModel({modelo!r},device='cpu',compute_type='int8')
segs,info=m.transcribe({video!r},language={lang!r},word_timestamps=True,vad_filter=True)
out=[{{'start':s.start,'end':s.end,'text':s.text,'words':[{{'w':w.word,'s':w.start,'e':w.end,'p':w.probability}} for w in s.words]}} for s in segs]
json.dump({{'idioma':info.language,'segmentos':out}},open({salida!r},'w'),ensure_ascii=False)
"""
    subprocess.run(NICE + [WHISPER_PY, "-I", "-c", codigo], check=True)


def cargar_transcripcion(ruta):
    """Acepta {"idioma": .., "segmentos": [..]} o una lista de segmentos a secas (formato de otras herramientas)."""
    d = json.load(open(ruta))
    if isinstance(d, dict):
        return d.get("segmentos", []), d.get("idioma")
    return d, None


def palabras(segs):
    out = []
    for s in segs:
        for w in s.get("words", []):
            texto = w.get("w", w.get("word", ""))
            n = norm(texto)
            if n:
                out.append({"n": n, "txt": texto.strip(), "s": w.get("s", w.get("start")), "e": w.get("e", w.get("end")), "p": w.get("p", w.get("probability"))})
    return out


def tomas_repetidas(ws):
    """Pares de ventanas de VENTANA palabras casi iguales, a 2-120 s. Se agrupan en candidatas."""
    hits = []
    n = len(ws)
    for i in range(n - VENTANA):
        a = [w["n"] for w in ws[i:i + VENTANA]]
        if sum(1 for x in a if x not in VACIAS and len(x) > 2) < 2:
            continue
        for j in range(i + 1, n - VENTANA):
            d = ws[j]["s"] - ws[i]["s"]
            if d < DIST_MIN:
                continue
            if d > DIST_MAX:
                break
            b = [w["n"] for w in ws[j:j + VENTANA]]
            if a[0] != b[0] and a[1] != b[1]:
                continue  # barato: las tomas repetidas empiezan igual
            if SequenceMatcher(None, a, b).ratio() >= SIMILITUD:
                hits.append((i, j))
    # agrupar hits contiguos (la misma repetición produce muchas ventanas seguidas)
    grupos = []
    for i, j in hits:
        for g in grupos:
            if i - g["i1"] <= VENTANA + 2 and abs((j - i) - (g["j0"] - g["i0"])) <= 6:
                g["i1"], g["j1"] = max(g["i1"], i), max(g["j1"], j)
                break
        else:
            grupos.append({"i0": i, "i1": i, "j0": j, "j1": j})
    out = []
    for g in grupos:
        # la ventana puede arrancar una palabra antes de la repetición («publicarla. Primero…» frente a
        # «el. Primero…»): se alinea al primer par de palabras iguales para que el corte no se coma lo anterior
        i0, j0, k = g["i0"], g["j0"], 0
        while k < VENTANA - 1 and ws[i0 + k]["n"] != ws[j0 + k]["n"]:
            k += 1
        if ws[i0 + k]["n"] == ws[j0 + k]["n"]:
            i0, j0 = i0 + k, j0 + k
        p = ws[i0: g["i1"] + VENTANA]
        q = ws[j0: g["j1"] + VENTANA]
        out.append({
            "tipo": "toma_repetida", "desde": round(p[0]["s"], 2), "hasta": round(q[0]["s"], 2),
            "t": round(p[0]["s"], 2),
            "primera": {"desde": round(p[0]["s"], 2), "texto": " ".join(w["txt"] for w in p)},
            "segunda": {"desde": round(q[0]["s"], 2), "texto": " ".join(w["txt"] for w in q)},
            "corte_sugerido": [round(p[0]["s"], 2), round(q[0]["s"], 2)],
            "fuerza": "alta" if q[0]["s"] - p[0]["s"] <= 15 else "media",
            "nota": "La buena es la ÚLTIMA toma: cortar desde antes de la primera hasta justo antes de la segunda, "
                    "en un hueco entre palabras (envolvente ≤ −40 dB). Comprobar a oído/vista que no es una "
                    "repetición deliberada.",
        })
    return out


def contenido(x):
    return x not in VACIAS and len(x) > 2


def repeticiones_cercanas(ws, max_s=10.0):
    """n-gramas de 1-4 palabras repetidos a < max_s. Cuanto más corto el n-grama, más pegado tiene que estar
    (n=1,2: seguidos, «son son»; n=3: ≤ 4 palabras de por medio; n=4: ≤ 12). Devuelve (i, j, n) sobre ws."""
    out, N = [], len(ws)
    for n, holgura, necesita in ((4, 12, 2), (3, 4, 1), (2, 0, 1), (1, 0, 1)):
        for i in range(N - n):
            a = [w["n"] for w in ws[i:i + n]]
            if sum(contenido(x) for x in a) < necesita:
                continue
            for j in range(i + n, min(N - n + 1, i + n + holgura + 1)):
                if ws[j]["s"] - ws[i]["s"] > max_s:
                    break
                if [w["n"] for w in ws[j:j + n]] == a:
                    out.append((i, j, n))
                    break
    return out


def reinicios(ws):
    """Frase que se corta y arranca otra vez con las mismas primeras palabras (pausa ≥ 0,2 s, reinicio a ≤ 3 s)."""
    if not ws:
        return []
    runs, cur = [], [0]
    for k in range(1, len(ws)):
        if ws[k]["s"] - ws[k - 1]["e"] >= 0.2:
            runs.append(cur)
            cur = []
        cur.append(k)
    runs.append(cur)
    out = []
    for r1, r2 in zip(runs, runs[1:]):
        if ws[r2[0]]["s"] - ws[r1[-1]]["e"] > 3:
            continue
        for k in (3, 2):
            a, b = [ws[x]["n"] for x in r1[:k]], [ws[x]["n"] for x in r2[:k]]
            if len(a) == k and a == b and any(contenido(x) for x in a):
                out.append((r1[0], r2[0], k))
                break
    return out


def truncadas(segs):
    """Palabras que terminan en «…»/«-» o última palabra de segmento con baja probabilidad y pegada a lo siguiente."""
    out = []
    for k, sg in enumerate(segs):
        for m, w in enumerate(sg.get("words", [])):
            t = w.get("w", w.get("word", "")).strip()
            p = w.get("p", w.get("probability"))
            s0, e0 = w.get("s", w.get("start")), w.get("e", w.get("end"))
            ultima = m == len(sg["words"]) - 1
            hueco = (segs[k + 1]["start"] - sg["end"]) if ultima and k + 1 < len(segs) else 9
            if t.endswith(("...", "…", "-")) or (ultima and p is not None and p < 0.55 and hueco < 0.7 and k + 1 < len(segs)):
                out.append((s0, e0, t))
    return out


def sospechosas_ventanas(ws, segs, ruido_previo):
    """Ventanas (desde, hasta, motivo) a retranscribir: candidatas del transcript largo + palabras larguísimas +
    palabras truncadas. Las ráfagas de ruido las confirma _dsp.py por su cuenta."""
    vs = []
    for i, j, n in repeticiones_cercanas(ws) + reinicios(ws):
        vs.append((ws[i]["s"] - 1.5, ws[min(len(ws) - 1, j + n - 1)]["e"] + 1.5, "ngrama"))
    for w in ws:
        if w["e"] - w["s"] > PALABRA_LARGA and not any(c.isdigit() for c in w["txt"]):
            vs.append((w["s"] - 1.0, w["e"] + 0.5, "palabra_larga"))   # ancha: da contexto
            vs.append((w["s"] - 0.15, w["e"] + 0.3, "palabra_larga"))  # estrecha: el ASR no se traga lo de dentro
    for s0, e0, t in truncadas(segs):
        vs.append((s0 - 2.0, e0 + 2.5, "truncada"))
    return [{"id": k, "desde": round(max(0.0, a), 2), "hasta": round(b, 2), "motivo": m} for k, (a, b, m) in enumerate(vs)]


def evaluar_ventana(v, rt, ws):
    """Con las palabras retranscritas de una ventana corta, devuelve candidatas confirmadas (repetición o truncada)."""
    rw = [{"n": norm(w["w"]), "txt": w["w"].strip(), "s": w["s"], "e": w["e"], "p": w.get("p")} for w in rt]
    rw = [w for w in rw if w["n"]]
    pre = [w for w in ws if w["e"] <= v["desde"] and w["s"] >= v["desde"] - 10]
    post = [w for w in ws if w["s"] >= v["hasta"] and w["s"] <= v["hasta"] + 10]
    seq = pre + rw + post
    out = []
    for i, j, n in repeticiones_cercanas(seq) + reinicios(seq):
        # la segunda aparición tiene que caer en lo retranscrito; si no, no se ha confirmado con el audio corto
        if not (len(pre) <= j < len(pre) + len(rw)):
            continue
        a, b = seq[i], seq[j]
        out.append({"tipo": "repeticion_cercana", "t": round(a["s"], 2), "desde": round(a["s"], 2),
                    "hasta": round(b["s"], 2),
                    "primera": {"desde": round(a["s"], 2), "texto": " ".join(w["txt"] for w in seq[i:j + n])},
                    "segunda": {"desde": round(b["s"], 2), "texto": " ".join(w["txt"] for w in seq[j:j + n + 3])},
                    "corte_sugerido": [round(a["s"], 2), round(b["s"], 2)], "fuerza": "alta",
                    "ventana_retranscrita": " ".join(w["txt"] for w in rw), "origen": v["motivo"]})
    if v["motivo"] == "truncada":
        raros = [w for w in rw if w["txt"].endswith(("...", "…", "-")) or (len(w["n"]) == 1 and w["n"] not in "aoyeui")]
        if raros:
            w = raros[0]
            out.append({"tipo": "palabra_truncada", "t": round(w["s"], 2), "desde": round(w["s"], 2),
                        "hasta": round(w["e"], 2), "fuerza": "media",
                        "ventana_retranscrita": " ".join(x["txt"] for x in rw), "origen": v["motivo"],
                        "palabra": w["txt"]})
    return out


def deteccion_extra(video, wjson, ws, segs, modelo, idioma):
    """Ruidos no vocales + repeticiones/truncadas confirmadas con ventanas cortas. Devuelve (candidatas, error)."""
    import tempfile
    vs = sospechosas_ventanas(ws, segs, None)
    with tempfile.TemporaryDirectory() as td:
        vj, sj = os.path.join(td, "v.json"), os.path.join(td, "s.json")
        json.dump(vs, open(vj, "w"))
        r = subprocess.run(NICE + [WHISPER_PY, "-I", HELPER, video, wjson, vj, sj, idioma or "auto", modelo],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return [], "_dsp.py falló: " + r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "_dsp.py falló"
        res = json.load(open(sj))
    cands = []
    for v in vs:
        cands += evaluar_ventana(v, res["ventanas"].get(str(v["id"]), []), ws)
    for q in res["ruidos"]:
        if q["habla"]:
            continue
        cands.append({"tipo": "ruido_no_vocal", "t": q["desde"], "desde": q["desde"], "hasta": q["hasta"],
                      "fuerza": "alta", "pico_db": q["pico_db"], "planitud": q["planitud"], "zcr": q["zcr"],
                      "centroide": q["centroide"], "origen": q["origen"]})
    # misma repetición vista por dos ventanas: una sola candidata
    unicas = []
    for c in sorted(cands, key=lambda c: c["t"]):
        if any(u["tipo"] == c["tipo"] and abs(u["t"] - c["t"]) < 1.0 for u in unicas):
            continue
        unicas.append(c)
    return unicas, None


def ffmpeg_lineas(args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-v", "info", *args, "-f", "null", "-"],
                       capture_output=True, text=True)
    return r.stderr


def duracion(video):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                                capture_output=True, text=True).stdout.strip())


def audio(video, dur, con_voz=True):
    """Voz presente por ventanas de 30 s, silencios digitales y sonoridad integrada."""
    fallos, avisos, ventanas = [], [], []
    t = 0.0
    while t < dur - 1:
        txt = ffmpeg_lineas(["-ss", str(t), "-t", "30", "-i", video, "-vn", "-af", "volumedetect"])
        m = re.search(r"mean_volume: (-?[\d.]+) dB", txt)
        mv = float(m.group(1)) if m else -91.0
        ventanas.append({"t": round(t, 1), "mean_db": mv})
        if con_voz and mv < -45:
            fallos.append(f"sin voz/audio en {t:.0f}-{t + 30:.0f} s (media {mv} dB)")
        t += 30
    txt = ffmpeg_lineas(["-i", video, "-vn", "-af", "silencedetect=n=-80dB:d=2"])
    mudos = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", txt)]
    inicios = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", txt)]
    for s, d in zip(inicios, mudos):
        if s + d < dur - 0.5:  # el silencio final se avisa aparte
            # pausas de la grabación con puerta de ruido: aviso (ritmo); ≥ 10 s = audio perdido o espera sin cortar
            (fallos if d >= 10 else avisos).append(f"silencio digital de {d:.1f} s en {s:.1f} s")
    txt = ffmpeg_lineas(["-i", video, "-vn", "-af", "ebur128=peak=true"])
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", txt)
    pico = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", txt)
    return fallos, avisos, ventanas, (float(lufs[-1]) if lufs else None), (float(pico[-1]) if pico else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--whisper", help="transcripción ya hecha (lista de segmentos con words)")
    ap.add_argument("--modelo", default=os.environ.get("QA_VIDEO_MODELO") or "small",
                    help="modelo de faster-whisper (tiny, base, small, medium, large-v3…)")
    ap.add_argument("--idioma", default=os.environ.get("QA_VIDEO_IDIOMA") or "auto",
                    help="código de idioma del habla (es, en…) o «auto» para que lo detecte whisper")
    ap.add_argument("--sin-voz", action="store_true",
                    help="pieza sin voz (motion graphics): no exige voz por ventana; sí silencios digitales y tomas")
    ap.add_argument("--sin-deteccion-extra", action="store_true",
                    help="saltar ruidos no vocales / repeticiones cortas / truncadas (solo para pruebas; ok=false)")
    ap.add_argument("--sin-audio", action="store_true", help="saltar las medidas de audio (solo para pruebas)")
    a = ap.parse_args()
    v = os.path.abspath(a.video)
    base = os.path.splitext(v)[0]
    wjson = a.whisper or base + ".whisper.json"
    if not a.whisper and (not os.path.exists(wjson) or os.path.getmtime(wjson) < os.path.getmtime(v)):
        print(f"transcribiendo {v} …", file=sys.stderr)
        transcribir(v, wjson, a.modelo, a.idioma)
    segs, idioma_detectado = cargar_transcripcion(wjson)
    idioma = a.idioma if a.idioma not in ("", "auto") else (idioma_detectado or "auto")
    ws = palabras(segs)
    tomas = sorted(tomas_repetidas(ws), key=lambda c: (c["fuerza"] != "alta", c["t"]))

    fallo_extra = None
    if not a.sin_deteccion_extra:
        extra, fallo_extra = deteccion_extra(v, wjson, ws, segs, a.modelo, idioma)
        clasicas = list(tomas)
        for c in extra:  # lo que ya cubre una toma repetida clásica no se duplica (el ruido sí es otra cosa)
            if c["tipo"] == "ruido_no_vocal" or not any(
                    abs(c["t"] - o["t"]) <= 3 or abs(c["t"] - o["segunda"]["desde"]) <= 3 for o in clasicas):
                tomas.append(c)
        tomas.sort(key=lambda c: (c["fuerza"] != "alta", c["t"]))
    dec_path = base + ".decisiones.json"
    decis = json.load(open(dec_path)).get("tomas", []) if os.path.exists(dec_path) else []
    pendientes = []
    for c in tomas:
        d = next((d for d in decis if abs(d["t"] - c["t"]) <= 3 or abs(d["t"] - c.get("segunda", {}).get("desde", c["t"])) <= 3), None)
        c["decision"] = d
        if not d or d.get("veredicto") not in ("cortada", "no-es-toma") or not d.get("motivo"):
            pendientes.append(c)

    dur = duracion(v)
    fallos_audio, avisos_audio, ventanas, lufs, pico = ([], [], [], None, None) if a.sin_audio else audio(v, dur, not a.sin_voz)
    if fallo_extra:
        fallos_audio.append("detección extra no ejecutada: " + fallo_extra)
    ok = not pendientes and not fallos_audio and not a.sin_audio and not a.sin_deteccion_extra
    res = {"video": v, "duracion_s": round(dur, 2), "ok": ok, "transcripcion": wjson, "idioma": idioma,
           "tomas_candidatas": tomas, "tomas_sin_decidir": len(pendientes),
           "fallos_audio": fallos_audio, "avisos_audio": avisos_audio, "lufs": lufs, "pico_dbfs": pico, "ventanas_30s": ventanas,
           "audio_medido": not a.sin_audio, "sin_voz": a.sin_voz, "deteccion_extra": not a.sin_deteccion_extra}
    json.dump(res, open(base + ".revision.json", "w"), ensure_ascii=False, indent=1)

    mm = lambda s: f"{int(s // 60)}:{s % 60:04.1f}"
    md = [f"# Revisión de `{os.path.basename(v)}`", "",
          f"**{'OK' if ok else 'NO PASA'}** · {mm(dur)} · {lufs} LUFS · pico {pico} dBFS", "",
          f"## Candidatas a corte (tomas, repeticiones, truncadas, ruidos): {len(tomas)}, {len(pendientes)} sin decidir", "",
          "«alta» = la repetición llega en ≤ 15 s (casi siempre toma falsa). «media» = puede ser una explicación que "
          "se retoma: escuchar antes de decidir.", ""]
    for c in tomas:
        d = c["decision"]
        dec = f"{'· ' + d['veredicto'] + ': ' + d.get('motivo', '') if d else '· SIN DECIDIR'}"
        if c["tipo"] == "toma_repetida":
            md += [f"- [{c['fuerza']}] **{mm(c['primera']['desde'])} → {mm(c['segunda']['desde'])}** {dec}",
                   f"  - 1.ª: «{c['primera']['texto']}»", f"  - 2.ª: «{c['segunda']['texto']}»"]
        elif c["tipo"] == "repeticion_cercana":
            md += [f"- [{c['fuerza']}] **repetición cercana {mm(c['desde'])} → {mm(c['hasta'])}** {dec}",
                   f"  - «{c['primera']['texto']}» … «{c['segunda']['texto']}»", f"  - ventana: «{c['ventana_retranscrita']}»"]
        elif c["tipo"] == "palabra_truncada":
            md += [f"- [{c['fuerza']}] **palabra truncada {mm(c['desde'])}** «{c['palabra']}» {dec}",
                   f"  - ventana: «{c['ventana_retranscrita']}»"]
        else:
            md += [f"- [{c['fuerza']}] **ruido no vocal {mm(c['desde'])}-{mm(c['hasta'])}** (pico {c['pico_db']} dB, "
                   f"planitud {c['planitud']}, zcr {c['zcr']}) {dec}"]
    md += ["", f"## Audio: {len(fallos_audio)} fallos", ""] + [f"- {f}" for f in fallos_audio] + \
         ["", f"## Avisos (no bloquean): {len(avisos_audio)}", ""] + [f"- {f}" for f in avisos_audio]
    open(base + ".revision.md", "w").write("\n".join(md) + "\n")
    print("\n".join(md))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
