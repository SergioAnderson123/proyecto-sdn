#!/usr/bin/env python3
"""Demo SEGURA y determinista de origen_suplantado() (apps/ids/integrador/integrador.py): no genera trafico de
suplantacion real, no toca ONOS/el Policy Mapper ni ningun switch. Usa el integrador real contra un ONOS falso en
memoria (mismo patron que herramientas/comparar_estrategias_drop.py y tests/lab7-r5/llamar.py), con dos casos fijos:

  Caso 1 (normal)    : un host interno ataca hacia afuera; la MAC de la alerta coincide con la que ONOS conoce
                       para esa IP -> se bloquea (posible C2).
  Caso 2 (suplantado): la MISMA alerta, pero con una MAC distinta a la que ONOS conoce para esa IP interna -> NO
                       se bloquea (alguien esta inventando la IP de un tercero para hacer que lo bloqueen a el).

Uso: python3 apps/ids/herramientas/demo_origen_suplantado.py
"""
import importlib
import json
import logging
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "integrador"))
for _k, _v in {"ONOS_URL": "http://onos.test", "ONOS_USER": "u", "ONOS_PASS": "p", "HOME_NET": "10.0.0.0/24",
               "LISTA_BLANCA": "10.0.0.99/32,10.0.0.10/32", "MAX_SEVERITY": "2", "P_R5": "42000", "BLOCK_SEC": "300"}.items():
    os.environ.setdefault(_k, _v)
integ = importlib.import_module("integrador")
logging.disable(logging.CRITICAL)

IP_INTERNA = "10.0.0.21"
MAC_REAL = "00:11:22:33:44:55"           # la MAC real del host 10.0.0.21, la que ONOS conoce
MAC_ATACANTE = "aa:bb:cc:dd:ee:ff"       # la MAC de quien manda el paquete inventando la IP de 10.0.0.21
BORDE_HOST = "of:00000000000000a1"


class Resp:
    def __init__(self, cuerpo=None):
        self._c, self.status_code, self.text = cuerpo or {}, 200, json.dumps(cuerpo or {})

    def json(self):
        return self._c


class OnosFalso:
    """Conoce UN solo host (10.0.0.21) con su MAC real; no se usa red ni Policy Mapper de verdad."""

    def __init__(self):
        self.posts = 0

    def __call__(self, metodo, ruta, **kw):
        if metodo == "GET" and ruta == "/hosts":
            return Resp({"hosts": [{"ipAddresses": [IP_INTERNA], "mac": MAC_REAL, "locations": [{"elementId": BORDE_HOST}]}]})
        if metodo == "POST" and ruta == "/flows":
            self.posts += 1
            return Resp({"flows": [{"deviceId": f["deviceId"], "flowId": "1"} for f in kw["json"]["flows"]]})
        if metodo == "POST":   # revocar_sesion (I11): sin Policy Mapper configurado, simplemente no hace nada
            return Resp({"status": "sin_mapper"})
        return Resp()


def evento(mac_alerta):
    """Host interno (10.0.0.21) atacando hacia afuera, con la MAC `mac_alerta` en la copia que vio Suricata."""
    return {"event_type": "alert", "timestamp": "2026-11-24T15:22:00.000000+0000", "src_ip": IP_INTERNA, "src_port": 54321,
            "dest_ip": "198.51.100.9", "dest_port": 80, "direction": "to_server", "proto": "TCP",
            "ether": {"src_mac": mac_alerta, "dest_mac": "ff:ff:ff:ff:ff:ff"},
            "alert": {"severity": 1, "signature_id": 9000002, "signature": "LOCAL Port scan SYN"}}


def correr_caso(titulo, mac_alerta):
    ev = evento(mac_alerta)
    onos = OnosFalso()
    integ.onos = onos                                         # ONOS falso ANTES de llamar nada (mac_de() lo usa)
    suplantado = integ.origen_suplantado(ev, IP_INTERNA)      # la funcion bajo prueba, llamada directamente primero
    st = {"bloqueadas": {}}
    integ.procesar(ev, st)
    bloqueada = IP_INTERNA in st["bloqueadas"]

    print(f"=== {titulo} ===")
    print(f"  MAC que trae la alerta de Suricata : {mac_alerta}")
    print(f"  MAC que ONOS conoce para {IP_INTERNA} : {MAC_REAL}")
    print(f"  origen_suplantado(alerta, ip)       : {suplantado}")
    print(f"  Se bloqueo a {IP_INTERNA}?            : {'SI' if bloqueada else 'NO'}")
    print(f"  Llamadas POST /flows a ONOS         : {onos.posts}")
    print()
    return suplantado, bloqueada


def main():
    s1, b1 = correr_caso("Caso 1: MAC real (sin suplantacion)", MAC_REAL)
    s2, b2 = correr_caso("Caso 2: MAC distinta (origen suplantado)", MAC_ATACANTE)

    fallas = []
    if s1 is not False or b1 is not True:
        fallas.append("Caso 1: con la MAC real se esperaba origen_suplantado=False y bloqueo=SI")
    if s2 is not True or b2 is not False:
        fallas.append("Caso 2: con la MAC distinta se esperaba origen_suplantado=True y bloqueo=NO")

    if fallas:
        print("RESUMEN: FALLAS")
        for f in fallas:
            print(f"  - {f}")
        return 1

    print("RESUMEN: origen_suplantado() protege correctamente al dueño legítimo de la IP interna. Cuando la MAC")
    print("de la alerta no coincide con la que ONOS conoce para esa IP, el integrador NO lo bloquea (evita que un")
    print("atacante externo inculpe a un tercero inventando su IP).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
