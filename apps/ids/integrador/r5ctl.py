#!/usr/bin/env python3
"""r5ctl - línea de comandos de administración de R5 (seguridad perimetral).

  r5ctl estado                    resumen: bloqueos, espejo y últimas alertas
  r5ctl bloqueos                  IPs bloqueadas por R5 en ONOS
  r5ctl alertas [-n 20]           últimas alertas accionables (severidad <= 2) de Suricata
  r5ctl bloquear IP [--seg 600]   bloqueo manual de una IP en el Core (o en --dispositivo)
  r5ctl desbloquear IP            retira el bloqueo (falso positivo)

Variables de entorno: ONOS_URL, ONOS_USER, ONOS_PASS, APP_ID, P_R5, CORE_DEVICE, EVE_PATH.
Los bloqueos manuales y los del integrador usan el mismo appId, así que aparecen juntos.
"""
import argparse
import ipaddress
import json
import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import topologia  # noqa: E402

TOPO = topologia.aplicar_entorno()      # con TOPOLOGIA definida: nodos ONOS, cores y nombres de los switches salen de topologia.yaml

ONOS_URL = os.getenv("ONOS_URL", "http://localhost:8181/onos/v1")      # varios nodos separados por coma: se usa el primero que responda
AUTH = (os.getenv("ONOS_USER", "onos"), os.getenv("ONOS_PASS", "rocks"))
APP_ID = os.getenv("APP_ID", "org.campus.r5")
PRIORIDAD = int(os.getenv("P_R5", "42000"))
CORES = [d.strip() for d in os.getenv("CORE_DEVICES", "").split(",") if d.strip()] or [os.getenv("CORE_DEVICE", "of:0000000000000001")]
CORE = CORES[0]
EVE = os.getenv("EVE_PATH", "/var/log/suricata/eve-alerts.json")
MAX_SEVERIDAD = int(os.getenv("MAX_SEVERITY", "2"))
PRIO_ESPEJO = int(os.getenv("P_ESPEJO", "41000"))   # misma variable que lab/espejo.py
NOMBRES = {"of:0000000000000001": "s1 Core", "of:0000000000000002": "s2", "of:0000000000000003": "s3", "of:0000a223f2c04547": "s1 Core", "of:00001a749039894a": "s2 borde (h1,h2)", "of:0000ca272d265744": "s3 borde (h3,h4)"}
if TOPO:
    NOMBRES.update(topologia.nombres_switches(TOPO))


def peticion(metodo, ruta, **kw):
    """Llama a ONOS probando cada nodo del clúster; devuelve la primera respuesta que no sea un fallo de red o un 5xx."""
    ultimo = None
    for base in [u.strip().rstrip("/") for u in ONOS_URL.split(",") if u.strip()]:
        try:
            r = requests.request(metodo, f"{base}{ruta}", auth=AUTH, timeout=5, **kw)
        except requests.RequestException as e:
            ultimo = f"{base}: {e}"
            continue
        if r.status_code >= 500:
            ultimo = f"{base}: HTTP {r.status_code}"
            continue
        return r
    sys.exit(f"error: no se pudo hablar con ONOS ({ultimo})")


def onos(metodo, ruta, **kw):
    r = peticion(metodo, ruta, **kw)
    if r.status_code >= 400:
        sys.exit(f"error: ONOS respondió HTTP {r.status_code}: {r.text[:200]}")
    return r


def ip_valida(texto):
    try:
        return str(ipaddress.IPv4Address(texto))
    except ValueError:
        sys.exit(f"error: '{texto}' no es una IPv4 válida")


def flujos_r5():
    """[(ip, direccion, flujo)] de los DROP de R5: por IP de origen (direccion="origen", el caso de siempre) o, si existen,
    por IP de destino (direccion="destino", los de C9: la lista negra de IPs/dominios maliciosos)."""
    res = []
    r = peticion("GET", f"/flows/application/{APP_ID}")
    if r.status_code == 404:      # ONOS responde 404 mientras R5 no haya instalado ningún flujo (el appId aún no existe)
        return res
    if r.status_code >= 400:
        sys.exit(f"error: ONOS respondió HTTP {r.status_code}: {r.text[:200]}")
    for f in r.json().get("flows", []):
        criterios = {c["type"]: c["ip"].split("/")[0] for c in f["selector"]["criteria"] if c["type"] in ("IPV4_SRC", "IPV4_DST")}
        if "IPV4_SRC" in criterios:
            res.append((criterios["IPV4_SRC"], "origen", f))
        elif "IPV4_DST" in criterios:
            res.append((criterios["IPV4_DST"], "destino", f))
    return sorted(res, key=lambda x: x[2].get("life", 0))


def alertas_recientes(n):
    try:
        with open(EVE, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400000))
            lineas = f.read().decode("utf8", "replace").splitlines()
    except OSError as e:
        sys.exit(f"error: no se pudo leer {EVE} ({e}); ejecuta r5ctl dentro del contenedor o define EVE_PATH")
    out = []
    for l in reversed(lineas):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        a = e.get("alert", {})
        if a.get("severity", 99) <= MAX_SEVERIDAD:
            out.append((e.get("timestamp", "")[11:23], e.get("src_ip"), e.get("dest_ip"), e.get("dest_port"),
                        a.get("severity"), a.get("signature")))
        if len(out) >= n:
            break
    return out


def tabla(filas, cabecera):
    anchos = [max(len(str(x)) for x in col) for col in zip(cabecera, *filas)]
    linea = lambda fila: "  ".join(str(x).ljust(w) for x, w in zip(fila, anchos))
    print(linea(cabecera))
    print(linea(["-" * w for w in anchos]))
    for fila in filas:
        print(linea(fila))


def cmd_bloqueos(_):
    fl = flujos_r5()
    if not fl:
        print("Sin bloqueos de R5 en ONOS.")
        return
    # "por" (direccion) va al FINAL de la fila a propósito: apps/warroom/telemetry.py parsea esta salida con una
    # expresión regular que no ancla el final de línea, asumiendo el orden "ip switch prioridad paquetes vida s..."
    # desde el principio; una columna nueva insertada ANTES de "switch" rompería ese parseo.
    tabla([(ip, NOMBRES.get(f["deviceId"], f["deviceId"]), f["priority"], f.get("packets", 0), f"{f.get('life', 0)} s",
            f"{f.get('timeout', 0)} s" + (" (permanente)" if f.get("isPermanent") else " de inactividad"), direccion)
           for ip, direccion, f in fl], ["IP bloqueada", "switch", "prioridad", "paquetes", "vida", "timeout", "por"])


def cmd_alertas(a):
    al = alertas_recientes(a.n)
    if not al:
        print(f"Sin alertas de severidad <= {MAX_SEVERIDAD}.")
        return
    tabla(al, ["hora", "origen", "destino", "puerto", "sev", "firma"])


def cmd_estado(a):
    fl = flujos_r5()
    print(f"Bloqueos activos de R5: {len(fl)}")
    if len(CORES) == 1 and not TOPO:      # laboratorio de un solo Core: entrante / saliente / interno, como antes
        core = onos("GET", f"/flows/{CORE}").json().get("flows", [])
        def sentido(f):
            cr = {c["type"]: c.get("ip") or c.get("port") for c in f["selector"]["criteria"]}
            if "IN_PORT" in cr:
                return "entrante"
            return "interno" if cr.get("IPV4_DST") == cr.get("IPV4_SRC") else "saliente"
        espejo = [(sentido(f), f.get("packets", 0)) for f in core if f["priority"] == PRIO_ESPEJO]
        print("Espejo al IDS:", ", ".join(f"{d} {p} paquetes" for d, p in espejo) or "NO instalado")
        print(f"Flujos en el Core: {len(core)}\n")
    else:                                  # dos cores: reglas y paquetes copiados en cada uno
        print("Espejo al IDS (reglas / paquetes copiados por core):")
        for dev in CORES:
            flujos = onos("GET", f"/flows/{dev}").json().get("flows", [])
            reglas = [f for f in flujos if f["priority"] == PRIO_ESPEJO]
            estado = f"{len(reglas)} reglas, {sum(f.get('packets', 0) for f in reglas)} paquetes" if reglas else "NO instalado"
            print(f"  {NOMBRES.get(dev, dev)}: {estado}  (flujos en el switch: {len(flujos)})")
        print()
    cmd_bloqueos(a)
    print("\nÚltimas alertas accionables:")
    try:
        cmd_alertas(argparse.Namespace(n=5))
    except SystemExit as e:
        print(e)


def cmd_bloquear(a):
    ip = ip_valida(a.ip)
    dispositivos = [a.dispositivo] if a.dispositivo else CORES      # por defecto, en todos los cores (ECMP: entra por cualquiera)
    regla = {"flows": [{"priority": PRIORIDAD, "timeout": a.seg, "isPermanent": a.seg == 0, "deviceId": d,
                        "treatment": {"instructions": []},
                        "selector": {"criteria": [{"type": "ETH_TYPE", "ethType": "0x0800"},
                                                  {"type": "IPV4_SRC", "ip": f"{ip}/32"}]}} for d in dispositivos]}
    onos("POST", "/flows", params={"appId": APP_ID}, json=regla)
    print(f"Bloqueada {ip} en {', '.join(NOMBRES.get(d, d) for d in dispositivos)}"
          + (" (permanente)" if a.seg == 0 else f" por {a.seg} s de inactividad") + ".")


def cmd_desbloquear(a):
    ip = ip_valida(a.ip)
    objetivo = [f for i, _, f in flujos_r5() if i == ip]
    if not objetivo:
        sys.exit(f"{ip} no está bloqueada por R5.")
    for f in objetivo:
        onos("DELETE", f"/flows/{f['deviceId']}/{f['id']}")
    print(f"Desbloqueada {ip} ({len(objetivo)} flujo(s) retirado(s)). "
          "El integrador la olvida en su próxima reconciliación (hasta RECONCILE_SEC s).")


def main():
    p = argparse.ArgumentParser(prog="r5ctl", description="Administración de R5 (seguridad perimetral)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("estado", help="resumen general").set_defaults(f=cmd_estado)
    sub.add_parser("bloqueos", help="IPs bloqueadas").set_defaults(f=cmd_bloqueos)
    s = sub.add_parser("alertas", help="últimas alertas accionables")
    s.add_argument("-n", type=int, default=15)
    s.set_defaults(f=cmd_alertas)
    s = sub.add_parser("bloquear", help="bloqueo manual de una IP")
    s.add_argument("ip")
    s.add_argument("--seg", type=int, default=300, help="timeout de inactividad en segundos; 0 = permanente")
    s.add_argument("--dispositivo", help="deviceId del switch (por defecto, todos los cores)")
    s.set_defaults(f=cmd_bloquear)
    s = sub.add_parser("desbloquear", help="retira el bloqueo de una IP")
    s.add_argument("ip")
    s.set_defaults(f=cmd_desbloquear)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
