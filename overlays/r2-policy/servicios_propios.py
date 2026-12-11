"""servicios_propios.py: servicios que el superadmin registra desde el panel (ya desplegados en algún host), guardados
aparte de policy.yaml -- mismo patrón que roles_propios.py pero para el catálogo `services:` en vez de `roles:`.

Formato de `servicios.yaml` (donde diga SERVICIOS_PATH, o junto a policy.yaml; si no existe, no hay servicios propios):
    servicios:
      laboratorio_virtual:
        ip: 10.0.0.50
        tcp: 8110
        acceso: [docente, alumno]      # roles que lo alcanzan de entrada; el resto queda denegado (igual que policy.yaml)

Esto NO levanta nada: el servicio ya debe estar corriendo en esa IP/puerto. Solo le dice a los scripts de R2 que existe
y quién puede llegar a él, para que `policy_tables.sincronizar()` instale las reglas en las tablas de rol."""
import ipaddress
import os
import re
from typing import Optional

import yaml

NOMBRE_VALIDO = re.compile(r"^[a-z][a-z0-9_]{2,30}$")


class ServicioInvalido(ValueError):
    pass


def ruta(ruta_politica: str) -> str:
    return os.getenv("SERVICIOS_PATH") or os.path.join(os.path.dirname(os.path.abspath(ruta_politica)), "servicios.yaml")


def _cargar(archivo: str) -> dict:
    if not os.path.isfile(archivo):
        return {}
    with open(archivo, encoding="utf8") as f:
        return yaml.safe_load(f) or {}


def leer(archivo: str) -> dict:
    """{nombre: {ip, tcp, acceso}}; vacío si el archivo no existe."""
    return _cargar(archivo).get("servicios") or {}


def guardar(archivo: str, servicios: dict) -> None:
    temporal = archivo + ".tmp"
    with open(temporal, "w", encoding="utf8") as f:
        yaml.safe_dump({"servicios": servicios} if servicios else {}, f, allow_unicode=True, sort_keys=True)
    os.replace(temporal, archivo)


def roles_elegibles(politica: dict) -> list:
    """Roles a los que se les puede dar acceso a un servicio propio (todos menos superadmin: ese ya alcanza todo)."""
    return sorted(r for r in politica.get("roles", {}) if r != "superadmin")


def definir(politica: dict, propios: dict, nombre: str, ip: str, tcp, acceso) -> dict:
    """Valida un alta (o el reemplazo de un servicio propio) y devuelve la entrada. `politica` ya trae aplicados `propios`."""
    if not isinstance(nombre, str) or not NOMBRE_VALIDO.match(nombre):
        raise ServicioInvalido("el nombre debe tener de 3 a 31 letras minúsculas, números o '_', y empezar por letra")
    if nombre not in propios and nombre in politica.get("services", {}):
        raise ServicioInvalido(f"«{nombre}» ya existe en policy.yaml")
    try:
        ipaddress.IPv4Address(ip)
    except (ipaddress.AddressValueError, ValueError):
        raise ServicioInvalido("ip inválida")
    try:
        tcp = int(tcp)
    except (TypeError, ValueError):
        raise ServicioInvalido("tcp inválido")
    if not (0 < tcp < 65536):
        raise ServicioInvalido("tcp debe estar entre 1 y 65535")
    elegibles = set(roles_elegibles(politica))
    acceso = sorted(set(acceso or []))
    if not acceso or any(r not in elegibles for r in acceso):
        raise ServicioInvalido("elija al menos un rol válido para el acceso")
    return {"ip": ip, "tcp": tcp, "acceso": acceso}


def aplicar(politica: dict, propios: dict) -> dict:
    """Añade los servicios propios y sus reglas a una política recién cargada (la modifica y la devuelve)."""
    for nombre, d in sorted(propios.items()):
        if nombre in politica.get("services", {}) or not NOMBRE_VALIDO.match(nombre):
            continue                                       # nunca pisa un servicio de policy.yaml
        politica.setdefault("services", {})[nombre] = {"ip": d["ip"], "tcp": int(d["tcp"])}
        for rol in d.get("acceso", []):
            info = politica.get("roles", {}).get(rol)
            if not info:
                continue
            politica.setdefault("rules", []).append({"src": info["matriz"], "dst": nombre, "allow": True})
    return politica
