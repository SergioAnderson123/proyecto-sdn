#!/usr/bin/env python3
"""UDP Flood perimetral (R5): dispara "LOCAL UDP Flood (perimetral)" (sid 9000005, overlays/r5-ids/local.rules).

Se corre en vm-atacante, como root. Solo contra el laboratorio (ver _comun.py). La regla solo mira los puertos
de servicio (80, 8001-8003, 8101-8105): fuera de esos puertos Suricata no la cuenta, aunque el paquete llegue
igual. Umbral: 150 paquetes en 2 s, por origen.

    sudo python3 udp_flood.py --destino 10.0.0.40 --puerto 8001
    sudo python3 udp_flood.py --destino 10.0.0.40 --puerto 8001 --dry-run
"""
import argparse
import random

from _comun import limitar, requiere_scapy, validar_lab

PUERTOS_DE_SERVICIO = [80, 8001, 8002, 8003, 8101, 8102, 8103, 8104, 8105]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.40", help="IP del laboratorio con un servicio real")
    ap.add_argument("--puerto", type=int, default=8001, choices=PUERTOS_DE_SERVICIO,
                     help="tiene que ser uno de los puertos que la regla vigila")
    ap.add_argument("--count", type=int, default=200, help="paquetes a enviar (sid 9000005 dispara con 150 en 2s)")
    ap.add_argument("--pps", type=int, default=100)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.count, a.pps)

    print(f"UDP flood -> {a.destino}:{a.puerto}: {a.count} paquetes a {a.pps} pps. Regla esperada: sid 9000005.")
    if a.dry_run:
        return

    scapy = requiere_scapy()
    scapy.conf.verb = 0
    paquetes = [scapy.IP(dst=a.destino) / scapy.UDP(sport=random.randint(20000, 60000), dport=a.puerto)
                / scapy.Raw(b"X" * 32) for _ in range(a.count)]
    scapy.send(paquetes, inter=1.0 / a.pps)
    print("listo.")


if __name__ == "__main__":
    main()
