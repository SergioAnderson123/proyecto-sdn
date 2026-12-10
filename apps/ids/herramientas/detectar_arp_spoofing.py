#!/usr/bin/env python3
"""Detector de ARP Spoofing para R5, a partir de las ubicaciones IP/MAC que ONOS ya rastrea.

Suricata no tiene firma para el protocolo ARP (solo inspecciona tcp/udp/icmp/http/...), así que esta detección no puede
vivir en local.rules: se hace sondeando /onos/v1/hosts y comparando, para cada IP, la MAC que ONOS ve ahora contra la
última MAC estable de esa IP. Cuando una IP que llevaba >= ESTABLE_SEC con la misma MAC cambia de MAC de golpe, se trata
como una IP suplantada y se inyecta una alerta sintética en el eve-alerts.json del sensor: desde ahí, el integrador la
procesa exactamente igual que cualquier alerta real de Suricata (bloqueo + revocación de sesión + registro del incidente),
sin modificar integrador.py.

Solo se bloquea cuando se identifica la IP propia del atacante (otra IP que ONOS asocia a la misma MAC que usurpó la
víctima): sin eso no hay a quién bloquear, y NUNCA se cae de respaldo a bloquear la IP de la víctima.

Una IP vista por primera vez nunca dispara (no hay con qué compararla): esto es un problema concreto para las IP de
gateway virtual (p.ej. 10.0.1.254), que nunca generan tráfico propio y por tanto ONOS nunca las "aprende" como host.
Para esos casos se puede sembrar de antemano la asociación legítima conocida con ARP_CONFIABLES (ver abajo), en vez de
esperar a que el detector la aprenda solo.

Se ejecuta desde el propio sensor (node-sec-1 o node-sec-2), fuera de los contenedores:

    cd ~/proyecto-sdn && set -a; . infra/ids/.env; set +a
    python3 apps/ids/herramientas/detectar_arp_spoofing.py            # corre indefinidamente, Ctrl+C para parar
    python3 apps/ids/herramientas/detectar_arp_spoofing.py --una-vez  # un solo sondeo (para pruebas)

Variables: ONOS_URL, ONOS_USER (onos), ONOS_PASS (rocks), ARP_POLL_SEC (2), ARP_ESTABLE_SEC (5), EVE_CONTENEDOR (r5-suricata).
ARP_CONFIABLES: semillas "ip=mac,ip=mac,..." ya consideradas estables desde el arranque (p.ej. los gateways virtuales):
  ARP_CONFIABLES="10.0.1.254=02:00:5e:00:00:fe,10.0.2.254=02:00:5e:00:00:fe"
"""
import argparse
import base64
import ipaddress
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ONOS_URL = os.environ.get("ONOS_URL", "http://localhost:8181/onos/v1")
ONOS_USER = os.environ.get("ONOS_USER", "onos")
ONOS_PASS = os.environ.get("ONOS_PASS", "rocks")
POLL_SEC = float(os.environ.get("ARP_POLL_SEC", "2"))
ESTABLE_SEC = float(os.environ.get("ARP_ESTABLE_SEC", "5"))
CONTENEDOR = os.environ.get("EVE_CONTENEDOR", "r5-suricata")
EVE_PATH = os.environ.get("EVE_PATH", "/var/log/suricata/eve-alerts.json")
SID, FIRMA = 9000006, "LOCAL ARP Spoofing (suplantacion de IP)"


def parsear_confiables(texto):
    """"ip=mac,ip=mac" -> {ip: mac.lower()}; ignora entradas vacías o mal formadas (se avisa, no se corta el arranque)."""
    confiables = {}
    for par in (texto or "").split(","):
        par = par.strip()
        if not par:
            continue
        ip, _, mac = par.partition("=")
        ip, mac = ip.strip(), mac.strip().lower()
        if not ip or not mac:
            print(f"AVISO: entrada inválida en ARP_CONFIABLES: '{par}'", file=sys.stderr)
            continue
        try:
            ipaddress.IPv4Address(ip)
        except ValueError:
            print(f"AVISO: '{ip}' en ARP_CONFIABLES no es una IPv4 válida", file=sys.stderr)
            continue
        confiables[ip] = mac
    return confiables


CONFIABLES = parsear_confiables(os.environ.get("ARP_CONFIABLES", ""))


# ---------------------------------------------------------------- lógica pura (sin red ni procesos): se prueba aparte
def ip_propia(mac, bindings_actuales, ip_excluida):
    """Otra IP (!= ip_excluida) que ONOS asocia ahora mismo con `mac`: la IP real del host que está suplantando.

    Devuelve None si no se conoce ninguna otra IP de ese host todavía: en ese caso no hay a quién bloquear."""
    for ip, m in bindings_actuales.items():
        if m == mac and ip != ip_excluida:
            return ip
    return None


def detectar_cambios(estado, actuales, ahora, estable_sec):
    """Compara `actuales` ({ip: mac}) contra `estado` ({ip: {"mac","desde"}}, se actualiza in-place) y devuelve la
    lista de suplantaciones detectadas: (ip_victima, mac_atacante, ip_atacante_o_None).

    Un cambio de MAC solo cuenta como suplantación si la IP llevaba >= estable_sec con la MAC anterior (evita falsos
    positivos por el churn normal de ARP/DHCP justo después de un arranque). La IP vista por primera vez nunca dispara."""
    eventos = []
    for ip, mac in actuales.items():
        previo = estado.get(ip)
        if previo is None:
            estado[ip] = {"mac": mac, "desde": ahora}
            continue
        if previo["mac"] != mac:
            if ahora - previo["desde"] >= estable_sec:
                eventos.append((ip, mac, ip_propia(mac, actuales, ip)))
            estado[ip] = {"mac": mac, "desde": ahora}     # la nueva MAC pasa a ser la referencia: no se re-dispara en cada sondeo
    return eventos


def alerta_json(ip_victima, mac_atacante, ip_atacante):
    """Evento EVE sintético: src=IP real del atacante, dest=IP suplantada. normalizar_alerta() del integrador solo exige
    event_type/alert.severity/src_ip/dest_ip válidos (ver apps/ids/integrador/integrador.py); el resto es informativo."""
    ahora = time.strftime("%Y-%m-%dT%H:%M:%S.000000+0000", time.gmtime())
    return json.dumps({
        "timestamp": ahora, "event_type": "alert", "in_iface": "arp-watch",
        "src_ip": ip_atacante, "dest_ip": ip_victima,
        "proto": "ARP", "pkt_src": "arp-watch",
        "ether": {"src_mac": mac_atacante, "dest_mac": None},
        "alert": {"action": "allowed", "gid": 1, "signature_id": SID, "rev": 1, "signature": FIRMA,
                  "category": "Attempted Spoof", "severity": 1},
        "direction": "to_server",
    }, ensure_ascii=False)


# ---------------------------------------------------------------- E/S: ONOS REST y el contenedor del sensor
def onos_get(ruta):
    """GET a ONOS probando cada nodo de ONOS_URL (separados por coma); devuelve el JSON decodificado."""
    cab = {"Authorization": "Basic " + base64.b64encode(f"{ONOS_USER}:{ONOS_PASS}".encode()).decode()}
    ultimo = None
    for base in [u.strip().rstrip("/") for u in ONOS_URL.split(",") if u.strip()]:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{base}{ruta}", headers=cab), timeout=5) as r:
                return json.loads(r.read().decode("utf8", "replace"))
        except (urllib.error.URLError, socket.timeout, OSError, ValueError) as e:
            ultimo = f"{base}: {e}"
            continue
    raise RuntimeError(f"no se pudo hablar con ONOS ({ultimo})")


def leer_bindings():
    """{ip: mac} actual según ONOS (un host puede traer varias IP; todas cuentan)."""
    bindings = {}
    for h in onos_get("/hosts").get("hosts", []):
        mac = (h.get("mac") or "").lower()
        if not mac:
            continue
        for ip in h.get("ipAddresses", []):
            try:
                ipaddress.IPv4Address(ip)
            except ValueError:
                continue
            bindings[ip] = mac
    return bindings


def inyectar(linea):
    """Agrega `linea` al eve-alerts.json del sensor, DENTRO del contenedor (el único lado con el volumen en escritura).

    Se manda por stdin a `cat >>` en vez de interpolar en el shell: evita cualquier problema de escapado con el JSON."""
    subprocess.run(["sudo", "docker", "exec", "-i", CONTENEDOR, "sh", "-c", f"cat >> {EVE_PATH}"],
                    input=linea + "\n", text=True, check=True, timeout=10)


# ---------------------------------------------------------------- bucle principal
def vigilar(una_vez=False):
    estado = {ip: {"mac": mac, "desde": 0.0} for ip, mac in CONFIABLES.items()}   # ip -> {"mac": str, "desde": epoch}
    if estado:
        print(f"Sembrado con {len(estado)} asociación(es) confiable(s): {estado}")
    print(f"Vigilando ARP spoofing vía ONOS ({ONOS_URL}), sondeo cada {POLL_SEC}s, estable={ESTABLE_SEC}s. Ctrl+C para parar.")
    while True:
        ahora = time.time()
        try:
            actuales = leer_bindings()
        except RuntimeError as e:
            print(f"AVISO: {e}", file=sys.stderr)
            actuales = None
        if actuales is not None:
            macs_antes = {ip: info["mac"] for ip, info in estado.items()}   # detectar_cambios ya actualiza `estado` in-place
            for ip, mac, ip_atacante in detectar_cambios(estado, actuales, ahora, ESTABLE_SEC):
                if not ip_atacante:
                    print(f"SUPLANTACION {ip}: ahora con MAC {mac}, pero no se conoce otra IP de ese host todavia; no se bloquea nada.")
                    continue
                print(f"SUPLANTACION {ip} (antes {macs_antes.get(ip)}): atacante real = {ip_atacante} ({mac})")
                try:
                    inyectar(alerta_json(ip, mac, ip_atacante))
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                    print(f"AVISO: no se pudo inyectar la alerta ({e})", file=sys.stderr)
        if una_vez:
            return
        time.sleep(POLL_SEC)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--una-vez", action="store_true", help="un solo sondeo (para pruebas, sin bucle)")
    a = ap.parse_args()
    try:
        vigilar(una_vez=a.una_vez)
    except KeyboardInterrupt:
        print("\nDetenido.")


if __name__ == "__main__":
    main()
