#!/usr/bin/env python3
"""Mutation testing pequeño de R5, SIN dependencias nuevas (no usa mutmut ni cosmic-ray: no estaban instaladas ni
en el proyecto). Cubre el alcance mas pequeño que pide la tarea: deduplicacion de alertas, lista blanca,
clasificacion por severidad y la regla DROP.

Como funciona: para cada mutacion de la lista, copia apps/ids a una carpeta temporal (nunca toca el repositorio
real), cambia UNA linea del archivo copiado por su version mutada, corre ahi dentro solo las pruebas mas
relacionadas con esa funcion, y borra la copia al terminar. Si esas pruebas fallan con el mutante, quedo "MUERTA"
(bien: las pruebas lo detectaron). Si pasan igual, "SOBREVIVIO" (hueco de cobertura a revisar).

Uso:  python3 apps/ids/herramientas/mutaciones.py
Codigo de salida: 0 si todas las mutaciones murieron; 1 si alguna sobrevivio o no se pudo aplicar.
"""
import os
import shutil
import subprocess
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # raiz del repo

MUTACIONES = [
    {
        "nombre": "deduplicacion: clave_evento() deja de distinguir por el puerto de destino",
        "archivo": "apps/ids/herramientas/medicion_lib.py",
        "original": 'return (a.get("src"), a.get("src_port"), a.get("dst"), a.get("dst_port"), a.get("sid"))',
        "mutado": 'return (a.get("src"), a.get("src_port"), a.get("dst"), a.get("sid"))',
        "pruebas": ["apps/ids/tests/test_medicion.py"],
    },
    {
        "nombre": "lista blanca: en_lista_blanca() devuelve lo contrario",
        "archivo": "apps/ids/integrador/integrador.py",
        "original": "    return en(a, LISTA_BLANCA)",
        "mutado": "    return not en(a, LISTA_BLANCA)",
        "pruebas": ["apps/ids/tests/test_lab7_r5.py", "apps/ids/tests/test_integrador.py"],
    },
    {
        "nombre": "clasificacion: el limite de severidad se vuelve estricto (<=  ->  <)",
        "archivo": "apps/ids/integrador/integrador.py",
        "original": "return ACCION_BLOQUEAR if severidad <= MAX_SEVERITY else ACCION_REGISTRAR",
        "mutado": "return ACCION_BLOQUEAR if severidad < MAX_SEVERITY else ACCION_REGISTRAR",
        "pruebas": ["apps/ids/tests/test_lab7_r5.py"],
    },
    {
        "nombre": "regla DROP: isPermanent pasa a True (el bloqueo dejaria de expirar solo)",
        "archivo": "apps/ids/integrador/integrador.py",
        "original": '"isPermanent": False,',
        "mutado": '"isPermanent": True,',
        "pruebas": ["apps/ids/tests/test_lab7_r5.py"],
    },
]


def correr_mutacion(m):
    """Aplica UNA mutacion en una copia temporal de R5/ y corre sus pruebas ahi. Devuelve (estado, detalle)."""
    with tempfile.TemporaryDirectory(prefix="r5-mutacion-") as tmp:
        destino = os.path.join(tmp, "R5")
        shutil.copytree(os.path.join(RAIZ, "apps", "ids"), os.path.join(destino, "apps", "ids"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        ruta = os.path.join(destino, m["archivo"])
        texto = open(ruta, encoding="utf-8").read()
        n = texto.count(m["original"])
        if n != 1:
            return "ERROR", f"se esperaba 1 coincidencia del texto original en {m['archivo']}, hubo {n} (el codigo pudo haber cambiado)"
        open(ruta, "w", encoding="utf-8").write(texto.replace(m["original"], m["mutado"], 1))
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", *m["pruebas"]], cwd=destino, capture_output=True, text=True)
        if r.returncode == 0:
            ultima = (r.stdout.strip().splitlines() or [""])[-1]
            return "SOBREVIVIO", f"las pruebas pasaron IGUAL con el mutante (hueco de cobertura a revisar): {ultima}"
        ultima = (r.stdout.strip().splitlines() or [""])[-1]
        return "MUERTA", f"las pruebas fallaron con el mutante (bien detectado): {ultima}"


def main():
    print("Mutation testing pequeño de R5 (sin dependencias nuevas; cada mutacion corre en una copia temporal,")
    print("nunca en el repositorio real).\n")
    resultados = []
    for m in MUTACIONES:
        estado, detalle = correr_mutacion(m)
        resultados.append((m["nombre"], estado, detalle))
        print(f"[{estado:10}] {m['nombre']}")
        print(f"             {detalle}\n")

    muertas = sum(1 for _, e, _ in resultados if e == "MUERTA")
    sobrevivientes = [n for n, e, _ in resultados if e == "SOBREVIVIO"]
    errores = [n for n, e, _ in resultados if e == "ERROR"]
    print(f"RESUMEN: {muertas}/{len(resultados)} mutantes detectados (MUERTA).")
    if sobrevivientes:
        print("Sobrevivieron (revisar las pruebas de esa area):")
        for n in sobrevivientes:
            print(f"  - {n}")
    if errores:
        print("Con error (no se pudo aplicar la mutacion):")
        for n in errores:
            print(f"  - {n}")
    return 1 if (sobrevivientes or errores) else 0


if __name__ == "__main__":
    sys.exit(main())
