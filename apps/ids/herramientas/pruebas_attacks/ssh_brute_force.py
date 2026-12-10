#!/usr/bin/env python3
"""SSH Brute Force (R3/R4, firma "LOCAL SSH Brute Force (conexiones repetidas)", sid 9000060).

No hay ningun sshd real dentro de HOME_NET (los servicios del campus son HTTP en 8001-8105); se usa el puerto 2222
como puerto de prueba. Suricata no puede ver el contenido de un intento de autenticacion SSH real (va cifrado tras
el intercambio de llaves), asi que la deteccion es por TASA de conexiones nuevas, igual que fail2ban: este script
solo abre y cierra conexiones TCP repetidas (no manda credenciales ni intenta autenticarse de verdad).

    python3 ssh_brute_force.py --destino 10.0.0.10 --puerto 2222
"""
import argparse
import socket
import time

from _comun import limitar, validar_lab


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.10")
    ap.add_argument("--puerto", type=int, default=2222)
    ap.add_argument("--count", type=int, default=15, help="intentos; el umbral de la regla es 10 en 10 s")
    ap.add_argument("--pps", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.count, a.pps)

    print(f"SSH Brute Force (solo conexiones, sin autenticar) -> {a.destino}:{a.puerto}: {a.count} intentos. "
          f"Regla esperada: sid 9000060.")
    if a.dry_run:
        return

    for i in range(a.count):
        try:
            with socket.create_connection((a.destino, a.puerto), timeout=1):
                pass
        except OSError:
            pass          # puerto cerrado o sin respuesta: el intento de conexion ya salio (eso es lo que mide la regla)
        time.sleep(1.0 / a.pps)
    print("listo.")


if __name__ == "__main__":
    main()
