#!/usr/bin/env python3
"""Lista negra ESTATICA de IPs maliciosas, C9 (R5): "LOCAL Destino en lista negra de IPs maliciosas (C9)" (sid
9000053) o su variante en sentido contrario (sid 9000054). Dispara con cualquier protocolo (icmp, tcp o udp)
hacia/desde 203.0.113.60 o 203.0.113.61 (las IPs de ejemplo de overlays/r5-ids/local.rules).

A diferencia del resto de R5, que bloquea siempre por IPV4_SRC (al atacante), aqui el integrador bloquea por
IPV4_DST (ver decidir_destino en apps/ids/integrador/integrador.py): nadie llega a ese destino. Para que el
integrador de verdad instale el DROP, ademas de esta regla hace falta que su entorno tenga
BLACKLIST_DESTINOS=203.0.113.60/32,203.0.113.61/32 (vacio por defecto; sin esto configurado, la regla solo alerta,
no bloquea: es la doble verificacion de C9).

Debe correr DESDE un host de HOME_NET (como h1, h2 o server), no desde vm-atacante.

    python3 blacklist_destino.py --destino 203.0.113.60
"""
import argparse
import ipaddress

from _comun import limitar, requiere_scapy, validar_lab

IPS_EJEMPLO = {"203.0.113.60", "203.0.113.61"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="203.0.113.60", choices=sorted(IPS_EJEMPLO))
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--pps", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.count, a.pps)
    ipaddress.ip_address(a.destino)   # ya validado por --choices, pero deja explicito que es una IP

    print(f"ICMP hacia IP en lista negra (C9) -> {a.destino}: {a.count} paquetes. Regla esperada: sid 9000053.")
    if a.dry_run:
        return

    scapy = requiere_scapy()
    scapy.conf.verb = 0
    scapy.send([scapy.IP(dst=a.destino) / scapy.ICMP() for _ in range(a.count)], inter=1.0 / a.pps)
    print("listo.")


if __name__ == "__main__":
    main()
