#!/usr/bin/env python3
"""Pruebas de revisar_video.py de punta a punta con un vídeo sintético (ffmpeg) y una transcripción de mentira:
candidatas, decisiones, medidas de audio y el revision.json que lee el guardia. Sin whisper (la detección extra
se sustituye por una que no encuentra nada). Uso: python3 test_revision.py"""
import contextlib, io, json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import revisar_video as R

casos = []


def caso(nombre, cond):
    casos.append((nombre, bool(cond)))
    print(("ok   " if cond else "FALLA ") + nombre)


def video(ruta, trozos):
    """trozos = [(segundos, con_tono)]: tono de 220 Hz a −20 dBFS (hace de voz) o silencio digital."""
    entradas, n = [], 0
    for seg, tono in trozos:
        src = f"sine=frequency=220:sample_rate=16000:duration={seg},volume=0.1" if tono else \
              f"anullsrc=r=16000:cl=mono,atrim=duration={seg}"
        entradas += ["-f", "lavfi", "-i", src]
        n += 1
    total = sum(s for s, _ in trozos)
    filtro = "".join(f"[{k}:a]" for k in range(n)) + f"concat=n={n}:v=0:a=1[a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *entradas, "-f", "lavfi", "-i",
                    f"color=c=black:s=320x240:d={total}", "-filter_complex", filtro, "-map", str(n) + ":v",
                    "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", ruta],
                   check=True)


def transcripcion(ruta, frases):
    segs = []
    for t0, texto in frases:
        ws, t = [], t0
        for p in texto.split():
            ws.append({"w": " " + p, "s": t, "e": t + 0.25, "p": 0.95})
            t += 0.3
        segs.append({"start": t0, "end": t, "text": texto, "words": ws})
    json.dump({"idioma": "es", "segmentos": segs}, open(ruta, "w"), ensure_ascii=False)


def revisar(v, *extra):
    R.deteccion_extra = lambda *a, **k: ([], None)   # sin whisper: la detección extra no encuentra nada
    sys.argv = ["revisar_video.py", v, "--whisper", v[:-4] + ".whisper.json", *extra]
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            R.main()
        except SystemExit as e:
            codigo = e.code
    return codigo, json.load(open(v[:-4] + ".revision.json"))


with tempfile.TemporaryDirectory() as d:
    FALSA = [(1.0, "primero abrimos la terminal y escribimos el"),
             (4.0, "primero abrimos la terminal y escribimos el comando de revisión"),
             (9.0, "al terminar el informe dice si el vídeo pasa o no pasa")]

    v = os.path.join(d, "tutorial.mp4")
    video(v, [(14, True)])
    transcripcion(v[:-4] + ".whisper.json", FALSA)
    codigo, r = revisar(v)
    caso("toma falsa sin decidir: NO PASA y código 1", codigo == 1 and r["ok"] is False)
    caso("una candidata toma_repetida sin decidir",
         r["tomas_sin_decidir"] == 1 and r["tomas_candidatas"][0]["tipo"] == "toma_repetida")
    caso("escribe el informe legible .revision.md", os.path.exists(v[:-4] + ".revision.md"))
    caso("con voz en todo el vídeo: 0 fallos de audio", r["fallos_audio"] == [])

    json.dump({"tomas": [{"t": 1.0, "veredicto": "no-es-toma"}]}, open(v[:-4] + ".decisiones.json", "w"))
    codigo, r = revisar(v)
    caso("una decisión sin motivo no cuenta", r["ok"] is False and r["tomas_sin_decidir"] == 1)

    json.dump({"tomas": [{"t": 1.2, "veredicto": "cortada", "motivo": "falso arranque, se deja la 2.ª"}]},
              open(v[:-4] + ".decisiones.json", "w"))
    codigo, r = revisar(v)
    caso("decidida (a ±3 s) y con audio bien: OK y código 0", codigo == 0 and r["ok"] is True)

    codigo, r = revisar(v, "--sin-audio")
    caso("--sin-audio nunca da OK (solo para pruebas)", r["ok"] is False)

    m = os.path.join(d, "mudo.mp4")
    video(m, [(5, True), (12, False), (5, True)])
    transcripcion(m[:-4] + ".whisper.json", [(0.5, "hola esto es una prueba"), (18.0, "y aquí seguimos hablando")])
    codigo, r = revisar(m)
    caso("12 s de silencio digital: fallo de audio que bloquea",
         r["ok"] is False and any("silencio digital" in f for f in r["fallos_audio"]))

    c = os.path.join(d, "corto.mp4")
    video(c, [(5, True), (3, False), (5, True)])
    transcripcion(c[:-4] + ".whisper.json", [(0.5, "hola esto es una prueba"), (9.0, "y aquí seguimos hablando")])
    codigo, r = revisar(c)
    caso("3 s de silencio: solo aviso de ritmo, pasa", r["ok"] is True and len(r["avisos_audio"]) == 1)

    s = os.path.join(d, "sinvoz.mp4")
    video(s, [(35, False)])
    transcripcion(s[:-4] + ".whisper.json", [])
    codigo, r = revisar(s)
    caso("35 s sin voz: fallo por ventana sin voz", any("sin voz" in f for f in r["fallos_audio"]))
    codigo, r = revisar(s, "--sin-voz")
    caso("--sin-voz no exige voz por ventana", r["ok"] is True)
    codigo, r = revisar(m, "--sin-voz")
    caso("--sin-voz sigue exigiendo que no haya silencios digitales largos",
         r["ok"] is False and any("silencio digital" in f for f in r["fallos_audio"]))

    lista = os.path.join(d, "lista.mp4")
    video(lista, [(14, True)])
    json.dump([{"start": 1, "end": 3, "text": "x", "words": [{"word": " hola", "start": 1, "end": 1.3}]}],
              open(lista[:-4] + ".whisper.json", "w"))
    codigo, r = revisar(lista)
    caso("acepta una transcripción en lista de segmentos (word/start/end)", r["ok"] is True)

bien = sum(1 for _, c in casos if c)
print(f"revisión: {bien}/{len(casos)}")
sys.exit(0 if bien == len(casos) else 1)
