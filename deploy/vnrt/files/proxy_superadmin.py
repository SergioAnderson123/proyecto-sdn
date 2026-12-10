#!/usr/bin/env python3
"""Puente TCP: escucha en el loopback del host y reenvia cada conexion al panel SALIENDO DESDE el namespace del equipo superadmin.

Para que el navegador de una persona sea visto por el panel como el equipo superadmin (el panel mira la IP de origen de la conexion y busca su sesion 802.1X en el mapper), las conexiones tienen
que salir por la interfaz del namespace `sa` (macvlan sa0, IP del DHCP). Un tunel SSH normal saldria por la IP del propio host y la red lo descartaria. No necesita paquetes: usa `os.setns` (Python 3.12).

Uso (en el host donde corre el namespace, con root):
    sudo python3 proxy_superadmin.py                      # 127.0.0.1:8490 -> 10.0.0.50:8480 desde el namespace `sa`
    sudo python3 proxy_superadmin.py --puerto 8490 --destino 10.0.0.50:8480 --ns sa
y desde el PC:  ssh -L 8490:127.0.0.1:8490 -p <puerto del host> ubuntu@<borde>   y abrir http://localhost:8490

SOLO escucha en loopback (se niega a otra direccion): quien tenga una terminal en el host puede usar el puente como superadmin, igual que ya puede entrar al namespace siendo root. Ctrl+C lo cierra.
"""
import argparse
import os
import socket
import sys
import threading

LOOPBACK = ("127.0.0.1", "::1", "localhost")


def conectar(ns: str, destino: tuple) -> socket.socket:
    """Abre la conexion con el destino DESDE el namespace (solo cambia el hilo que llama; el resto del proceso sigue en el namespace del host)."""
    fd = os.open(f"/var/run/netns/{ns}", os.O_RDONLY)
    try:
        os.setns(fd, os.CLONE_NEWNET)
    finally:
        os.close(fd)
    return socket.create_connection(destino, timeout=8)


def copiar(origen: socket.socket, destino: socket.socket) -> None:
    try:
        while True:
            datos = origen.recv(65536)
            if not datos:
                break
            destino.sendall(datos)
    except OSError:
        pass
    finally:
        for s in (origen, destino):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def atender(cliente: socket.socket, ns: str, destino: tuple, abrir=conectar) -> None:
    try:
        remoto = abrir(ns, destino)
    except OSError as e:
        print(f"no se pudo abrir {destino[0]}:{destino[1]} desde el namespace {ns}: {e}", file=sys.stderr)
        cliente.close()
        return
    remoto.settimeout(None)
    threading.Thread(target=copiar, args=(remoto, cliente), daemon=True).start()
    copiar(cliente, remoto)
    cliente.close()
    remoto.close()


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--escuchar", default="127.0.0.1", help="solo loopback")
    a.add_argument("--puerto", type=int, default=8490)
    a.add_argument("--destino", default="10.0.0.50:8480", help="ip:puerto del panel")
    a.add_argument("--ns", default="sa", help="namespace del equipo superadmin")
    arg = a.parse_args(argv)
    if arg.escuchar not in LOOPBACK:
        print("solo se escucha en loopback (127.0.0.1)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("hace falta root (sudo) para entrar al namespace", file=sys.stderr)
        return 2
    if not os.path.exists(f"/var/run/netns/{arg.ns}"):
        print(f"no existe el namespace {arg.ns}: arrancar el equipo superadmin primero (110_superadmin_equipo.yml accion=arrancar)", file=sys.stderr)
        return 2
    ip, puerto = arg.destino.rsplit(":", 1)
    destino = (ip, int(puerto))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", arg.puerto))
    srv.listen(16)
    print(f"puente en 127.0.0.1:{arg.puerto} -> {arg.destino} desde el namespace {arg.ns} (Ctrl+C para cerrar)", flush=True)
    try:
        while True:
            cliente, _ = srv.accept()
            threading.Thread(target=atender, args=(cliente, arg.ns, destino), daemon=True).start()
    except KeyboardInterrupt:
        print("cerrado")
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
