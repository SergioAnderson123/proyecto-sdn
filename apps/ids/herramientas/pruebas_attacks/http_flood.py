#!/usr/bin/env python3
"""HTTP GET/POST Flood, capa 7 (R4/R5): dos firmas de local.rules.

  --modo get   -> "LOCAL HTTP GET Flood" (sid 9000067, 100 en 5s)
  --modo post  -> "LOCAL HTTP POST Flood" (sid 9000068, 100 en 5s)

A diferencia de syn_flood.py --modo flood (sid 9000003, solo paquetes SYN), esto COMPLETA cada conexion TCP y
manda un request HTTP real; por eso necesita su propia firma basada en http.method, no en flags:S.

    python3 http_flood.py --destino 10.0.0.40 --puerto 8001 --modo get --count 150
"""
import argparse
import http.client
import time

from _comun import limitar, validar_lab


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.40")
    ap.add_argument("--puerto", type=int, default=8001)
    ap.add_argument("--modo", choices=["get", "post"], default="get")
    ap.add_argument("--count", type=int, default=150, help="el umbral de la regla es 100 en 5 s")
    ap.add_argument("--pps", type=int, default=50)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    limitar(a.count, a.pps)

    sid = 9000067 if a.modo == "get" else 9000068
    print(f"HTTP {a.modo.upper()} Flood -> {a.destino}:{a.puerto}: {a.count} peticiones a {a.pps} pps. Regla esperada: sid {sid}.")
    if a.dry_run:
        return

    metodo = "GET" if a.modo == "get" else "POST"
    # mas de 40 bytes: con un cuerpo minimo cada POST cuenta como fragmento de Slowloris (sid 9000066, dsize 1-40)
    cuerpo = b"x=" + b"a" * 64 if metodo == "POST" else None
    enviados = 0
    for _ in range(a.count):
        try:
            con = http.client.HTTPConnection(a.destino, a.puerto, timeout=1)
            con.request(metodo, "/", body=cuerpo, headers={"Connection": "close"})
            con.getresponse().read()
            con.close()
        except OSError:
            pass
        enviados += 1
        time.sleep(1.0 / a.pps)
    print(f"listo ({enviados} peticiones).")


if __name__ == "__main__":
    main()
