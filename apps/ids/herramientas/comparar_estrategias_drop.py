#!/usr/bin/env python3
"""Comparacion REPRODUCIBLE, sin red ni ONOS real, entre dos estrategias de DROP para un atacante EXTERNO:

  A) "solo-borde": CORE_DEVICES = [switch-borde]            (1 switch)
  B) "3-switches": CORE_DEVICES = [switch-borde, sw-core-1, sw-core-2]   (la que usa R5 hoy)

No toca ONOS, el Policy Mapper ni ningun switch real: usa el integrador de verdad (apps/ids/integrador/integrador.py, sin
parchear su logica) contra un ONOS FALSO en memoria (el mismo patron que tests/lab7-r5/llamar.py y los tests de
apps/ids/tests/test_lab7_r5.py), asi que se puede correr una y otra vez con el mismo resultado, en cualquier maquina,
sin VM. Uso:

    python3 apps/ids/herramientas/comparar_estrategias_drop.py [--k 20]

QUE SI MIDE (de verdad, ejecutando el codigo, no estimado):
  - Llamadas POST a ONOS por atacante bloqueado (aplicar() en integrador.py arma UNA sola peticion con un flujo
    por dispositivo, sea 1 o 3: por eso el numero de POST es IGUAL en las dos estrategias).
  - Reglas (entradas de TCAM) instaladas por atacante: 1 en "solo-borde", 3 en "3-switches".
  - Tiempo de proceso de principio a fin de los K atacantes (CPU del integrador: parseo, clasificar, decidir,
    armar la regla); al no haber red real de por medio, no incluye ninguna latencia de ONOS ni de los switches.

QUE NO MIDE (y por que): el beneficio real de "3-switches" que se discutio para la sustentacion -que un
atacante que entra por un core distinto al que ya tiene la regla queda cortado igual- es un efecto de ECMP y de
cuanto tarda ONOS en instalar la regla en CADA switch fisico. Eso depende de la red real (o de un simulador de
paquetes como Mininet) y no se puede reproducir con un ONOS en memoria que responde al instante. La evidencia
real de ese efecto ya esta en las mediciones del 24/11 (ver R5/guias (local)/02_prueba_escalabilidad.txt): con K=100
atacantes, sw-core-1 y sw-core-2 mostraban entre 0 y 2 paquetes pasados por atacante, contra 8-35 en el borde;
no es un resultado de este script, es el de esa prueba en la VNRT real.

NO inventa numeros: todo lo que imprime sale de ejecutar el integrador real tantas veces como hiciera falta.
"""
import argparse
import importlib
import json
import os
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ_R5 = os.path.dirname(AQUI)
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "integrador"))

# Mismos valores de laboratorio que usa tests/lab7-r5/llamar.py (no se toca nada real: ONOS_URL ni siquiera
# se resuelve, porque el ONOS que se usa aqui es el falso de mas abajo).
for _k, _v in {"ONOS_URL": "http://onos.test", "ONOS_USER": "u", "ONOS_PASS": "p", "HOME_NET": "10.0.0.0/24",
               "LISTA_BLANCA": "10.0.0.99/32,10.0.0.10/32", "MAX_SEVERITY": "2", "P_R5": "42000", "BLOCK_SEC": "300"}.items():
    os.environ.setdefault(_k, _v)
integ = importlib.import_module("integrador")
import logging  # noqa: E402
logging.disable(logging.CRITICAL)

DESTINO = "10.0.0.10"
BORDE = "of:0000000000000001"
CORE1, CORE2 = "of:0000000000000002", "of:0000000000000003"


class Resp:
    def __init__(self, cuerpo=None, codigo=200):
        self._c, self.status_code, self.text = cuerpo or {}, codigo, json.dumps(cuerpo or {})

    def json(self):
        return self._c


class OnosFalso:
    """Mismo doble de ONOS que usan las pruebas unitarias de R5 (ver llamar.py): responde al instante, sin red."""

    def __init__(self):
        self.n_posts, self.n_flujos = 0, 0

    def __call__(self, metodo, ruta, **kw):
        if metodo == "GET" and ruta == "/hosts":
            return Resp({"hosts": []})          # ningun host conocido: decidir() trata a todos como externos
        if metodo == "POST" and ruta == "/flows":
            flujos = kw["json"]["flows"]
            self.n_posts += 1
            self.n_flujos += len(flujos)
            return Resp({"flows": [{"deviceId": f["deviceId"], "flowId": str(1000 + i)} for i, f in enumerate(flujos)]})
        return Resp()


def evento_externo(ip, i, sid=9000002):
    """Una alerta de un atacante externo distinto cada vez (puerto de origen distinto, como un escaneo real)."""
    return {"event_type": "alert", "timestamp": "2026-11-24T15:22:00.000000+0000", "src_ip": ip, "src_port": 40000 + i,
            "dest_ip": DESTINO, "dest_port": 80, "direction": "to_server", "proto": "TCP",
            "alert": {"severity": 2, "signature_id": sid, "signature": "LOCAL Port scan SYN"}}


def correr_estrategia(nombre, core_devices, k):
    """Procesa K atacantes externos distintos con CORE_DEVICES = `core_devices`. Devuelve las metricas medidas."""
    integ.CORE_DEVICES = list(core_devices)
    integ.CORE_DEVICE = integ.CORE_DEVICES[0]
    onos = OnosFalso()
    integ.onos = onos
    st = {"bloqueadas": {}}
    t0 = time.perf_counter()
    for i in range(k):
        integ.procesar(evento_externo(f"203.0.113.{104 + i}", i), st)
    t1 = time.perf_counter()
    assert len(st["bloqueadas"]) == k, f"{nombre}: se esperaban {k} atacantes bloqueados, hubo {len(st['bloqueadas'])}"
    return {"nombre": nombre, "switches": len(core_devices), "atacantes": k, "posts_onos": onos.n_posts,
            "reglas_tcam": onos.n_flujos, "reglas_por_atacante": onos.n_flujos / k,
            "ms_totales_integrador": (t1 - t0) * 1000, "ms_por_atacante": (t1 - t0) * 1000 / k}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--k", type=int, default=20, help="atacantes externos distintos a procesar por estrategia (por defecto 20)")
    a = ap.parse_args()

    resultados = [
        correr_estrategia("solo-borde", [BORDE], a.k),
        correr_estrategia("3-switches (borde + 2 cores)", [BORDE, CORE1, CORE2], a.k),
    ]

    print(f"Comparacion de estrategias DROP para un atacante externo (K={a.k} atacantes, ONOS en memoria, sin red)\n")
    print(f"{'estrategia':30} {'switches':>9} {'POST a ONOS':>12} {'reglas TCAM':>12} {'reglas/atacante':>16} {'ms CPU/atacante':>16}")
    for r in resultados:
        print(f"{r['nombre']:30} {r['switches']:>9} {r['posts_onos']:>12} {r['reglas_tcam']:>12} "
              f"{r['reglas_por_atacante']:>16.1f} {r['ms_por_atacante']:>16.3f}")

    a_, b_ = resultados
    print(f"\nPOST a ONOS: IGUAL en las dos ({a_['posts_onos']} == {b_['posts_onos']}, uno por atacante en ambos casos: "
          "aplicar() arma todos los flujos del atacante en una sola peticion, sea 1 o 3 dispositivos).")
    print(f"Costo en TCAM: 3-switches usa {b_['reglas_tcam'] / a_['reglas_tcam']:.0f}x mas reglas que solo-borde "
          f"({b_['reglas_tcam']} vs {a_['reglas_tcam']} para los mismos {a.k} atacantes).")
    print("\nLo que este script NO puede medir (requiere la red real; ver el docstring): la cobertura ante ECMP, "
          "es decir, cuantos paquetes de un atacante cruzan un core que aun no tiene la regla.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
