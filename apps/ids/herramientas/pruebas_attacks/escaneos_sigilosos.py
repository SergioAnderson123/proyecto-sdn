#!/usr/bin/env python3
"""Escaneos sigilosos (R3, "ataques encubiertos"): FIN, NULL y Xmas, los tres de local.rules (30 puertos en 5 s):

  --modo fin   -> "LOCAL Escaneo sigiloso FIN"  (sid 9000040)
  --modo null  -> "LOCAL Escaneo sigiloso NULL" (sid 9000041)
  --modo xmas  -> "LOCAL Escaneo sigiloso Xmas"  (sid 9000042)

Son los escaneos clasicos para pasar firewalls con estado simple sin completar el saludo TCP (FIN/NULL/Xmas no
llevan el flag SYN, asi que muchos filtros que solo miran "nueva conexion" los dejan pasar). Aqui no hace falta:
el laboratorio los detecta por firma, no por estado. Se corre en vm-atacante, como root.

    sudo python3 escaneos_sigilosos.py --destino 10.0.0.10 --modo fin
    sudo python3 escaneos_sigilosos.py --destino 10.0.0.10 --modo xmas --dry-run
"""
import argparse
import random

from _comun import limitar, requiere_scapy, validar_lab

# flags de scapy: "" = NULL (ningun flag), "F" = FIN, "FPU" = Xmas (FIN+PUSH+URG)
MODOS = {"fin": "F", "null": "", "xmas": "FPU"}
SIDS = {"fin": 9000040, "null": 9000041, "xmas": 9000042}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.10")
    ap.add_argument("--modo", choices=list(MODOS), default="fin")
    ap.add_argument("--puertos", type=int, default=35, help="cuantos puertos distintos tocar (umbral: 30 en 5s)")
    ap.add_argument("--pps", type=int, default=20)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.puertos, a.pps, nombre_count="--puertos")

    print(f"Escaneo {a.modo} -> {a.destino}: {a.puertos} puertos a {a.pps} pps. Regla esperada: sid {SIDS[a.modo]}.")
    if a.dry_run:
        return

    scapy = requiere_scapy()
    scapy.conf.verb = 0
    puertos = random.sample(range(1, 65535), a.puertos)
    paquetes = [scapy.IP(dst=a.destino) / scapy.TCP(sport=random.randint(20000, 60000), dport=p,
                flags=MODOS[a.modo], seq=random.randint(0, 2**32 - 1)) for p in puertos]
    scapy.send(paquetes, inter=1.0 / a.pps)
    print("listo.")


if __name__ == "__main__":
    main()
