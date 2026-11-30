#!/usr/bin/env python3
"""Pruebas sintéticas de los detectores de texto de revisar_video.py (sin audio ni ASR). Uso: python3 test_detectores.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import revisar_video as R

casos = []


def caso(nombre, cond):
    casos.append((nombre, bool(cond)))
    print(("ok   " if cond else "FALLA ") + nombre)


def ws(texto, paso=0.3, arranque=0.0, pausas=()):
    out, t = [], arranque
    for k, p in enumerate(texto.split()):
        t += pausas[k] if k < len(pausas) and pausas[k] else 0
        out.append({"n": R.norm(p), "txt": p, "s": t, "e": t + paso * 0.9, "p": 0.9})
        t += paso
    return out


caso("«vamos a seguir» dos veces seguidas se ve como n-grama de 3",
     any(n == 3 for _, _, n in R.repeticiones_cercanas(ws("bien vamos a seguir vamos a seguir mi pregunta"))))
caso("«son son» seguido se ve", R.repeticiones_cercanas(ws("los modelos son son numeros")))
caso("lista retórica «otra vez, actúa otra vez» no es repetición",
     not R.repeticiones_cercanas(ws("reúne contexto otra vez actúa otra vez comprueba")))
caso("lo que se repite a más de 10 s no cuenta como repetición cercana",
     not R.repeticiones_cercanas(ws("vamos a seguir " + " ".join(f"p{k}" for k in range(40)) + " vamos a seguir", paso=0.5)))
caso("frase que se corta y arranca igual tras una pausa",
     R.reinicios(ws("fíjate que ninguna fíjate que ninguna frase", pausas=[0, 0, 0, 0.4])))
caso("inglés: frase que se corta y arranca igual",
     R.reinicios(ws("open the terminal open the terminal and type", pausas=[0, 0, 0, 0.5])))
segs = [{"start": 0, "end": 2, "words": [{"w": "el", "s": 0, "e": .3, "p": .9}, {"w": " modelo", "s": .3, "e": 2, "p": .5}]},
        {"start": 2.2, "end": 3, "words": [{"w": " Como...", "s": 2.2, "e": 3, "p": .9}]}]
caso("palabra truncada: «…» o última de segmento con baja probabilidad", len(R.truncadas(segs)) == 2)

falsa = ws("primero abrimos la terminal y escribimos el", arranque=1.0) + \
        ws("primero abrimos la terminal y escribimos el comando de revisión", arranque=4.0)
tr = R.tomas_repetidas(falsa)
caso("toma repetida a 3 s: una candidata «alta»", len(tr) == 1 and tr[0]["fuerza"] == "alta")
caso("toma repetida: corte sugerido del inicio de la 1.ª al de la 2.ª", tr and tr[0]["corte_sugerido"] == [1.0, 4.0])
previa = ws("antes de publicarla", arranque=0.0) + ws("primero abrimos la terminal y escribimos el", arranque=1.0) + \
         ws("primero abrimos la terminal y escribimos el comando", arranque=4.0)
tp = R.tomas_repetidas(previa)
caso("el corte sugerido no se come la palabra de antes de la toma falsa",
     len(tp) == 1 and tp[0]["corte_sugerido"] == [1.0, 4.0] and tp[0]["primera"]["texto"].startswith("primero"))
lejos = ws("primero abrimos la terminal y escribimos el", arranque=1.0) + \
        ws("primero abrimos la terminal y escribimos el comando", arranque=40.0)
tl = R.tomas_repetidas(lejos)
caso("toma repetida a 39 s: «media» (puede ser deliberada)", len(tl) == 1 and tl[0]["fuerza"] == "media")
caso("frases distintas: ninguna toma repetida",
     not R.tomas_repetidas(ws("hoy instalamos el agente y luego configuramos la memoria del proyecto con calma y sin prisa")))

bien = sum(1 for _, c in casos if c)
print(f"detectores: {bien}/{len(casos)}")
sys.exit(0 if bien == len(casos) else 1)
