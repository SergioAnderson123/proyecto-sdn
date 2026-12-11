"""Utilidades compartidas por las pruebas de apps/ids/herramientas/pruebas_attacks.

Solo el laboratorio propio (VNRT, Grupo 4): cada script valida el destino contra estas redes
antes de enviar un solo paquete, y nunca manda una cantidad sin tope (siempre --count con un
máximo razonable), igual que trafico_mixto.py e icmp_flood.sh del resto del proyecto.
"""
import ipaddress
import sys

REDES_LABORATORIO = [
    ipaddress.ip_network("10.0.0.0/16"),       # servicios + accesos (capa 3)
    ipaddress.ip_network("203.0.113.0/24"),    # red externa (vm-atacante, el "internet" simulado)
    ipaddress.ip_network("192.168.201.0/24"),  # gestion (controladores, switches)
    ipaddress.ip_network("10.20.11.0/24"),     # red del atacante hacia switch-borde
]

CONTEO_MAXIMO = 5000     # tope duro: ningun script manda mas que esto, ni con --count mas alto
PPS_MAXIMO = 500          # tope duro de paquetes por segundo


def validar_lab(ip_texto, nombre="--destino"):
    """Sale del programa si `ip_texto` no es una IP del laboratorio (nunca una del internet real)."""
    try:
        ip = ipaddress.ip_address(ip_texto)
    except ValueError:
        sys.exit(f"{nombre}: '{ip_texto}' no es una IP valida")
    if not any(ip in red for red in REDES_LABORATORIO):
        sys.exit(f"{nombre}: {ip} no es una IP del laboratorio (VNRT); me niego a mandarle nada")
    return ip_texto


def limitar(count, pps, nombre_count="--count", nombre_pps="--pps"):
    """Sale del programa si count o pps no tienen un tope razonable (nunca una rafaga sin limite)."""
    if count is None or count <= 0:
        sys.exit(f"{nombre_count} tiene que ser un entero positivo (nunca una rafaga sin fin)")
    if count > CONTEO_MAXIMO:
        sys.exit(f"{nombre_count}={count} supera el tope de este script ({CONTEO_MAXIMO}); si de verdad lo "
                  f"necesitas mas grande, sube CONTEO_MAXIMO en _comun.py a mano, con cuidado")
    if pps is not None and pps > PPS_MAXIMO:
        sys.exit(f"{nombre_pps}={pps} supera el tope de este script ({PPS_MAXIMO})")
    return count, pps


def requiere_scapy():
    try:
        import scapy.all as scapy  # noqa: F401
    except ImportError:
        sys.exit("falta scapy: sudo apt-get install -y python3-scapy")
    _precargar_arp(scapy)
    return scapy


def _precargar_arp(scapy):
    """scapy resuelve la MAC del siguiente salto por su cuenta (no lee la tabla ARP del sistema) y, si nadie contesta su
    pregunta, envia en difusion ("Mac address to reach destination not found"). El gateway virtual 203.0.113.254 solo
    existe como entrada ARP permanente en vm-atacante: se copian a la cache de scapy las vecinas que el kernel ya conoce."""
    try:
        with open("/proc/net/arp", encoding="utf-8") as f:
            for linea in f.read().splitlines()[1:]:
                ip, _tipo, banderas, mac = linea.split()[:4]
                if int(banderas, 16) & 0x2 and mac != "00:00:00:00:00:00":
                    scapy.conf.netcache.arp_cache[ip] = mac
    except (OSError, ValueError, AttributeError):
        pass       # sin /proc/net/arp (otro sistema) o sin esa cache: scapy se comporta como antes
