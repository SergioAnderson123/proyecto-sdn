#!/usr/bin/env python3
"""TLS SNI a dominio C2 (R5, firma "LOCAL Conexion TLS a dominio C2 (SNI)", sid 9000050): un ClientHello real con
el campo SNI = c2-demo.ejemplo-lab.test. Debe correr DESDE un host de HOME_NET (igual que c2_simulado.py), no desde
vm-atacante: la regla es $HOME_NET -> $EXTERNAL_NET.

Usa el binario `openssl` (TLS real, no hay que craftear el paquete a mano): el ClientHello sale igual aunque el
destino no hable TLS o la conexion nunca termine de armarse; por eso basta con un timeout corto.

    python3 tls_sni.py --destino 203.0.113.103 --puerto 443
"""
import argparse
import shutil
import subprocess
import sys

from _comun import validar_lab

DOMINIO_C2 = "c2-demo.ejemplo-lab.test"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--destino", default="203.0.113.103")
    ap.add_argument("--puerto", type=int, default=443)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    validar_lab(a.destino)
    if not shutil.which("openssl"):
        sys.exit("falta openssl (sudo apt-get install -y openssl)")

    print(f"TLS ClientHello con SNI={DOMINIO_C2} -> {a.destino}:{a.puerto}. Regla esperada: sid 9000050.")
    if a.dry_run:
        return

    try:
        subprocess.run(["openssl", "s_client", "-connect", f"{a.destino}:{a.puerto}", "-servername", DOMINIO_C2],
                       input=b"", timeout=5, capture_output=True)
    except subprocess.TimeoutExpired:
        pass        # el ClientHello ya salio antes del timeout; no se espera que el servidor responda TLS de verdad
    print("listo.")


if __name__ == "__main__":
    main()
