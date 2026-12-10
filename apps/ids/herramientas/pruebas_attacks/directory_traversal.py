#!/usr/bin/env python3
"""Directory Traversal (R3/R5, firma "LOCAL Directory Traversal", sid 9000063): "../" en la URI.

Peticion HTTP real, sin seguir el "../" a ningun archivo (el servidor de prueba responde lo que responda; lo que
importa para la regla es que el "../" viaje en la URI del GET).

    python3 directory_traversal.py --destino 10.0.0.40 --puerto 8001
"""
import argparse
import http.client

from _comun import validar_lab

RUTA = "/../../../../etc/passwd"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.40")
    ap.add_argument("--puerto", type=int, default=8001)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    print(f"Directory Traversal -> {a.destino}:{a.puerto}{RUTA}. Regla esperada: sid 9000063.")
    if a.dry_run:
        return

    con = http.client.HTTPConnection(a.destino, a.puerto, timeout=2)
    try:
        con.request("GET", RUTA, headers={"User-Agent": "Mozilla/5.0", "Connection": "close"})
        con.getresponse().read()
    except OSError:
        pass
    finally:
        con.close()
    print("listo.")


if __name__ == "__main__":
    main()
