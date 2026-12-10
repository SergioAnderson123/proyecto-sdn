#!/usr/bin/env python3
"""Servidor HTTP minimo que responde con el archivo de prueba EICAR, para disparar "LOCAL Archivo EICAR
detectado en el cuerpo HTTP (DPI de payload)" (sid 9000052, overlays/r5-ids/local.rules).

EICAR es la cadena de prueba estandar de la industria antivirus (eicar.org): un archivo de 68 bytes que CUALQUIER
antivirus/IDS reconoce como "archivo de prueba", sin ser malware real. No hace falta inventar nada peor: es
justo lo que la regla busca (file_data; content:"EICAR-STANDARD-ANTIVIRUS-TEST-FILE").

Se corre en vm-atacante (no necesita root, es solo un socket TCP normal):

    python3 eicar_server.py --puerto 8099

Y el cliente, desde `server` (10.0.0.10; es el unico host interno con salida a la red externa):

    curl -s http://203.0.113.103:8099/ -o /dev/null

La regla exige flow:established,to_client: hace falta la respuesta completa, por eso el cliente real (curl) y
no un paquete suelto.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EICAR = (b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(EICAR)))
        self.end_headers()
        self.wfile.write(EICAR)

    def log_message(self, fmt, *args):
        print("[eicar_server]", fmt % args)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--puerto", type=int, default=8099)
    a = ap.parse_args()
    print(f"sirviendo el EICAR de prueba en 0.0.0.0:{a.puerto} (Ctrl+C para parar)")
    ThreadingHTTPServer(("0.0.0.0", a.puerto), Handler).serve_forever()


if __name__ == "__main__":
    main()
