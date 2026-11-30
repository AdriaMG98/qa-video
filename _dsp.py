#!/usr/bin/env python3
"""Ayudante de revisar_video.py. Corre con el python que tenga numpy + faster-whisper (QA_VIDEO_PYTHON).

Hace dos cosas con el audio, que revisar_video.py (python del sistema, sin numpy) no puede:
  1. Ráfagas de ruido no vocal (carraspeo, tos): energía alta donde el ASR no oyó palabras, con carácter ruidoso
     (planitud espectral y cruces por cero altos frente a la voz del propio fichero).
  2. Retranscribir ventanas cortas SIN vad ni contexto previo: el ASR largo alucina o se come repeticiones; la ventana
     corta confirma qué se dice de verdad ahí.
Uso: _dsp.py AUDIO WHISPER.json VENTANAS.json SALIDA.json [IDIOMA|auto] [MODELO]
     (VENTANAS = [{"id":..,"desde":s,"hasta":s}, ...])
Salida: {"ruidos":[{desde,hasta,pico_db,planitud,zcr,centroide,origen,palabras_ventana}], "ventanas":{id:[{w,s,e,p}]}}
Licencia MIT. Ver LICENSE.
"""
import json, subprocess, sys
import numpy as np

SR = 16000
PALABRA_LARGA = 1.5   # s: una palabra que dura más es el ASR tragándose varias cosas


def cargar(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.float32)


def rasgos(x, fl=0.025, hop=0.010):
    n, h = int(fl * SR), int(hop * SR)
    nf = 1 + (len(x) - n) // h
    if nf <= 0:
        z = np.zeros(0)
        return z, z, z, z
    out = {k: np.zeros(nf) for k in ("db", "zcr", "pla", "cen")}
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    for a in range(0, nf, 4000):          # por lotes: 10 min = 60000 tramas
        b = min(nf, a + 4000)
        idx = np.arange(n)[None, :] + h * np.arange(a, b)[:, None]
        fr = x[idx]
        out["db"][a:b] = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
        out["zcr"][a:b] = (np.abs(np.diff(np.sign(fr), axis=1)) > 0).mean(1)
        sp = np.abs(np.fft.rfft(fr * win, axis=1)) + 1e-10
        out["pla"][a:b] = np.exp(np.log(sp).mean(1)) / sp.mean(1)
        out["cen"][a:b] = (sp * freqs).sum(1) / sp.sum(1)
    return out["db"], out["zcr"], out["pla"], out["cen"]


def ruidos(x, words):
    db, zcr, pla, cen = rasgos(x)
    n = len(db)
    if n == 0:
        return []
    # cubierto = el ASR puso ahí una palabra; las larguísimas solo cubren su arranque (el resto es dudoso)
    cub = np.zeros(n, bool)
    for w in words:
        s, e = w["s"], w["e"]
        if e - s > 0.8:
            e = s + 0.5
        cub[max(0, int((s - 0.03) * 100)): int((e + 0.03) * 100) + 1] = True
    voz = cub & (db > -35)
    ref = {"pla": float(np.median(pla[voz])) if voz.any() else 0.0, "zcr": float(np.median(zcr[voz])) if voz.any() else 0.0}
    res = []

    def rafaga(i0, i1, origen):
        i1 = min(i1, n)
        if i1 - i0 < 5:
            return
        seg = db[i0:i1]
        act = seg > -30
        if act.sum() < 20:                # menos de 0,2 s con energía real
            return
        # primera y última trama activas: el ruido es el tramo activo, no todo el hueco
        ia, ib = i0 + int(np.argmax(act)), i0 + len(act) - int(np.argmax(act[::-1]))
        # carácter de ruido frente a la voz del propio fichero: soplido/golpe de garganta, no vocal ni música ni teclas largas
        if (ib - ia) > 200 or pla[ia:ib].mean() < max(0.30, 1.8 * ref["pla"]) or zcr[ia:ib].mean() < 0.09:
            return
        r = {"desde": round(ia / 100, 2), "hasta": round(ib / 100, 2), "pico_db": round(float(seg.max()), 1),
             "planitud": round(float(pla[ia:ib].mean()), 2), "zcr": round(float(zcr[ia:ib].mean()), 2),
             "centroide": int(cen[ia:ib].mean()), "origen": origen, "activo_s": round(float(act.sum()) / 100, 2)}
        res.append(r)

    # 1) huecos del ASR >= 0,6 s con energía sostenida y fuerte
    ws = sorted(words, key=lambda w: w["s"])
    for a, b in zip(ws, ws[1:]):
        if b["s"] - a["e"] >= 0.6:
            i0, i1 = int((a["e"] + 0.08) * 100), int((b["s"] - 0.08) * 100)
            if i1 > i0 and db[i0:i1].max() >= -18:
                rafaga(i0, i1, "hueco_asr")
    # 2) dentro de palabras larguísimas (el ASR las infla): ráfaga ruidosa y fuerte
    for w in ws:
        if w["e"] - w["s"] > PALABRA_LARGA and not any(c.isdigit() for c in w["txt"]):
            i0, i1 = int((w["s"] + 0.5) * 100), int(w["e"] * 100)
            seg = db[i0:i1]
            act = (seg > -14) & (pla[i0:i1] > max(0.35, ref["pla"] * 2))
            if act.sum() >= 15:
                rafaga(i0, i1, "palabra_larga")
    # 3) soplido sostenido de espectro plano (carraspeo suave), aunque el ASR lo haya cubierto con una palabra:
    #    la voz solo llega a planitud > 0,6 en fricativas de ~0,2 s
    m = (pla > 0.6) & (db > -42) & (zcr > 0.2)
    i = 0
    while i < n:
        if m[i]:
            j = i
            while j < n and (m[j] or m[j:j + 4].any()):
                j += 1
            if j - i >= 30:
                res.append({"desde": round(i / 100, 2), "hasta": round(j / 100, 2), "pico_db": round(float(db[i:j].max()), 1),
                            "planitud": round(float(pla[i:j].mean()), 2), "zcr": round(float(zcr[i:j].mean()), 2),
                            "centroide": int(cen[i:j].mean()), "origen": "espectro_plano", "activo_s": round((j - i) / 100, 2)})
            i = j
        else:
            i += 1
    # una misma ráfaga vista por dos reglas: una sola
    res.sort(key=lambda r: r["desde"])
    fin = []
    for r in res:
        if fin and r["desde"] <= fin[-1]["hasta"] + 0.5:
            f = fin[-1]
            f["hasta"] = max(f["hasta"], r["hasta"])
            f["pico_db"] = max(f["pico_db"], r["pico_db"])
            f["origen"] += "+" + r["origen"]
        else:
            fin.append(r)
    return fin


def retranscribir(path, ventanas, modelo="small", idioma=None):
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    audio = decode_audio(path, sampling_rate=SR)
    m = WhisperModel(modelo, device="cpu", compute_type="int8")
    out = {}
    for v in ventanas:
        a, b = max(0.0, v["desde"]), min(len(audio) / SR, v["hasta"])
        segs, _ = m.transcribe(audio[int(a * SR): int(b * SR)], language=idioma, word_timestamps=True, vad_filter=False,
                               condition_on_previous_text=False, temperature=0.0, beam_size=5)
        out[str(v["id"])] = [{"w": w.word, "s": round(a + w.start, 2), "e": round(a + w.end, 2), "p": round(w.probability, 2)}
                             for s in segs for w in s.words]
    return out


def main():
    audio, wj, vj, salida = sys.argv[1:5]
    idioma = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] not in ("", "auto") else None
    modelo = sys.argv[6] if len(sys.argv) > 6 else "small"
    segs = json.load(open(wj))
    if isinstance(segs, dict):
        segs = segs.get("segmentos", [])
    words = [{"s": w.get("s", w.get("start")), "e": w.get("e", w.get("end")), "txt": w.get("w", w.get("word", ""))}
             for s in segs for w in s.get("words", [])]
    x = cargar(audio)
    rs = ruidos(x, words)
    ventanas = json.load(open(vj))
    # cada ráfaga se confirma retranscribiendo +-3 s; si ahí el ASR sí oye palabras dentro de la ráfaga, era habla
    for k, r in enumerate(rs):
        ventanas.append({"id": f"ruido{k}", "desde": r["desde"] - 3, "hasta": r["hasta"] + 3})
    rt = retranscribir(audio, ventanas, modelo, idioma) if ventanas else {}
    for k, r in enumerate(rs):
        # una palabra no dura más de 0,6 s: las infladas por el ASR no cuentan como habla en toda su extensión
        pal = [dict(w, e=min(w["e"], w["s"] + 0.6)) for w in rt.get(f"ruido{k}", [])]
        dentro = [w for w in pal if w["e"] > r["desde"] + 0.05 and w["s"] < r["hasta"] - 0.05]
        r["palabras_ventana"] = " ".join(w["w"].strip() for w in dentro)
        r["habla"] = bool(sum(min(w["e"], r["hasta"]) - max(w["s"], r["desde"]) for w in dentro) > 0.5 * (r["hasta"] - r["desde"]))
    json.dump({"ruidos": rs, "ventanas": {k: v for k, v in rt.items() if not k.startswith("ruido")}},
              open(salida, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
