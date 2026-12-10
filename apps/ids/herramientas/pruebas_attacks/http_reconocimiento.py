#!/usr/bin/env python3
"""HTTP Reconnaissance (R3/R5): dos firmas de local.rules.

  --modo rutas       -> "LOCAL HTTP Reconnaissance (ruta de escaneo)" (sid 9000061): /admin, /wp-admin, /phpmyadmin, /.git, /.env
  --modo user-agent   -> "LOCAL HTTP Reconnaissance (User-Agent de escaner)" (sid 9000062): nikto, gobuster, dirbuster, nmap

Son peticiones HTTP reales (GET), sin payload de explotacion: solo cambia la ruta o la cabecera User-Agent.

    python3 http_reconocimiento.py --destino 10.0.0.40 --puerto 8001 --modo rutas
"""
import argparse
import http.client

from _comun import validar_lab

RUTAS = ["/admin", "/wp-admin", "/phpmyadmin", "/.git", "/.env"]
USER_AGENTS = ["Nikto", "gobuster/3.6", "DirBuster-1.0", "Nmap Scripting Engine"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="10.0.0.40")
    ap.add_argument("--puerto", type=int, default=8001)
    ap.add_argument("--modo", choices=["rutas", "user-agent"], default="rutas")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    sid = 9000061 if a.modo == "rutas" else 9000062
    print(f"HTTP Reconnaissance ({a.modo}) -> {a.destino}:{a.puerto}. Regla esperada: sid {sid}.")
    if a.dry_run:
        return

    if a.modo == "rutas":
        for ruta in RUTAS:
            _get(a.destino, a.puerto, ruta, user_agent="Mozilla/5.0")
    else:
        for ua in USER_AGENTS:
            _get(a.destino, a.puerto, "/", user_agent=ua)
    print("listo.")


def _get(destino, puerto, ruta, user_agent):
    con = http.client.HTTPConnection(destino, puerto, timeout=2)
    try:
        con.request("GET", ruta, headers={"User-Agent": user_agent, "Connection": "close"})
        con.getresponse().read()
    except OSError:
        pass              # el servicio puede no existir en esa ruta; la peticion ya salio, que es lo que mide la regla
    finally:
        con.close()


if __name__ == "__main__":
    main()
