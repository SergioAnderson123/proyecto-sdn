#!/usr/bin/env python3
"""Chequeo de alcance ANTES de arrancar el War Room en modo real: comprueba, desde la maquina donde lo corras
(switch-borde, un sensor o tu laptop si llega), que puedes llegar a cada pieza del laboratorio. Asi sabes de antemano
que saldra en verde y que en rojo, en vez de descubrirlo en plena demo.

Comprueba, con el MISMO inventario y las MISMAS credenciales que usara el War Room:
  - SSH a cada VM con IP de gestion (el estado UP/DOWN del mapa),
  - ONOS REST (/cluster) en los nodos de control,
  - las metricas :9108 de cada exporter.

No cambia nada en el laboratorio: solo lee. Uso:
    export R5_PASS='...'; export ONOS_PASS='...'
    python3 apps/warroom/prevuelo.py
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import inventory
import ssh_manager
import telemetry

OK, FALLA = "  OK  ", " FALLA"


def main():
    inv = inventory.cargar_inventario()
    remoto = ssh_manager.Remoto(inv)
    problemas = 0

    print("Chequeo de alcance del War Room (modo real) — solo lectura\n")
    if not os.environ.get("R5_PASS"):
        print("AVISO: R5_PASS no esta exportada; el SSH por contrasena y el sudo remoto fallaran.\n")

    print("SSH a las VM (estado UP/DOWN del mapa):")
    for nombre, v in inv["vms"].items():
        ip = v.get("ip")
        if not ip:
            print(f"  [ -- ] {nombre:12} sin IP de gestion en el inventario (saldra DOWN)")
            continue
        ok = remoto.vivo(ip, timeout=6)
        problemas += not ok
        print(f"  [{OK if ok else FALLA}] {nombre:12} {ip}")

    print("\nONOS REST (/cluster):")
    onos = inv.get("onos", {})
    password = os.environ.get(onos.get("password_env", "ONOS_PASS"), "")
    alguno = False
    for url in onos.get("urls", []):
        cuerpo = telemetry._http(f"{url}/cluster", onos.get("usuario", "onos"), password, timeout=5)
        ok = bool(cuerpo)
        alguno = alguno or ok
        print(f"  [{OK if ok else FALLA}] {url}")
    if not alguno:
        problemas += 1
        print("        -> ningun nodo ONOS respondio (revisa ONOS_PASS y que llegues a 192.168.201.x:8181)")

    print("\nMetricas de los exporters (:9108):")
    for nombre, url in inv.get("exporters", {}).items():
        met = telemetry.parse_prometheus(telemetry._http(url, timeout=5))
        ok = bool(met)
        problemas += not ok
        print(f"  [{OK if ok else FALLA}] {nombre:12} {url}" + ("" if ok else "   (¿esta arriba r5-exporter? docker ps en ese sensor)"))

    print()
    if problemas == 0:
        print("LISTO: el War Room veria todo en verde. Arranca con:  python3 apps/warroom/server.py")
        return 0
    print(f"HAY {problemas} punto(s) que no respondieron. El War Room igual arranca (marca esos nodos DOWN, no crashea),")
    print("pero corrige lo de arriba si quieres verlos en verde. Lo mas comun: correrlo en una maquina que no alcanza")
    print("la red de gestion 192.168.201.x — en ese caso, correlo en switch-borde.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
