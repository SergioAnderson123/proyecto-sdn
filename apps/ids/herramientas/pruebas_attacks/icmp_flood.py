#!/usr/bin/env python3
"""ICMP Flood perimetral (R5): dispara "LOCAL ICMP Flood (perimetral)" (sid 9000004, overlays/r5-ids/local.rules).

Se corre en vm-atacante, como root (scapy necesita socket crudo). Solo contra el laboratorio (ver _comun.py).
La regla cuenta ICMP echo-request (itype 8) por origen: 150 en 2 s. Con los valores por defecto se cruza ese
umbral sin pasarse del tope de este script (ver _comun.CONTEO_MAXIMO).

    sudo python3 icmp_flood.py --destino 10.0.0.10
    sudo python3 icmp_flood.py --destino 10.0.0.10 --count 400 --pps 120 --dry-run   # solo muestra el plan

Luego, para quitar el bloqueo (si R5 te dejó en lista negra): deploy/vnrt/inspeccion/desbloquear.sh <mac-o-ip>.
"""
import argparse
import time

from _comun import limitar, requiere_scapy, validar_lab


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.10", help="IP del laboratorio (server por defecto)")
    ap.add_argument("--count", type=int, default=250, help="paquetes a enviar (sid 9000004 dispara con 150 en 2s)")
    ap.add_argument("--pps", type=int, default=100, help="paquetes por segundo")
    ap.add_argument("--dry-run", action="store_true", help="solo muestra el plan, no envia nada")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.count, a.pps)

    print(f"ICMP flood -> {a.destino}: {a.count} paquetes a {a.pps} pps "
          f"(~{a.count / a.pps:.1f} s). Regla esperada: sid 9000004.")
    if a.dry_run:
        return

    scapy = requiere_scapy()
    scapy.conf.verb = 0
    paquete = scapy.IP(dst=a.destino) / scapy.ICMP(type=8) / scapy.Raw(b"prueba-r5-icmp-flood")
    scapy.send([paquete] * a.count, inter=1.0 / a.pps)
    print("listo.")


if __name__ == "__main__":
    main()
