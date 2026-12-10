#!/usr/bin/env python3
"""C2 simulado (R3, "ataques encubiertos"): dos reglas de local.rules, ninguna de las dos se prueba desde
vm-atacante, porque las dos exigen que el trafico SALGA de la red interna (HOME_NET) hacia la externa:

  --modo dns  -> consulta DNS al dominio de prueba   -> "LOCAL Consulta DNS a dominio C2 (demo)" (sid 9000051)
  --modo http -> GET con cabecera X-R5-TEST-C2        -> "LOCAL Prueba C2 interno (cabecera X-R5-TEST-C2)" (sid 9000011)

El dominio "c2-demo.ejemplo-lab.test" NO existe de verdad: no hace falta que resuelva, Suricata mira el nombre
dentro del propio paquete DNS/HTTP, nunca la respuesta.

CORRE ESTO EN `server` (10.0.0.10), no en vm-atacante: server es el unico host interno con salida a la red
externa (203.0.113.0/24, la ruta que ya usa el retorno de R5); h1/h2 (rol Alumno) no llegan ahi.

    python3 c2_simulado.py --modo dns
    sudo python3 c2_simulado.py --modo http --destino 203.0.113.103
"""
import argparse

from _comun import requiere_scapy, validar_lab

DOMINIO_C2 = "c2-demo.ejemplo-lab.test"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modo", choices=["dns", "http"], default="dns")
    ap.add_argument("--destino", default="203.0.113.103", help="para --modo http: IP externa que conteste (vm-atacante)")
    ap.add_argument("--puerto", type=int, default=80)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.modo == "dns":
        print(f"Consulta DNS -> {DOMINIO_C2}. Regla esperada: sid 9000051.")
        if a.dry_run:
            return
        scapy = requiere_scapy()
        scapy.conf.verb = 0
        # a cualquier resolvedor alcanzable (basta con que el paquete salga; no necesita contestar nada)
        scapy.send(scapy.IP(dst="8.8.8.8") / scapy.UDP(dport=53)
                   / scapy.DNS(rd=1, qd=scapy.DNSQR(qname=DOMINIO_C2)))
        print("listo.")
        return

    validar_lab(a.destino)
    print(f"HTTP con cabecera X-R5-TEST-C2 -> {a.destino}:{a.puerto}. Regla esperada: sid 9000011.")
    if a.dry_run:
        return
    import urllib.request
    try:
        req = urllib.request.Request(f"http://{a.destino}:{a.puerto}/", headers={"X-R5-TEST-C2": "1"})
        urllib.request.urlopen(req, timeout=3)
    except Exception as e:
        print(f"(sin respuesta del servidor, no importa: el paquete ya salio) {e}")
    print("listo.")


if __name__ == "__main__":
    main()
