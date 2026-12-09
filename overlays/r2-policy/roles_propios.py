"""roles_propios.py: roles que el superadmin crea desde el panel, guardados aparte de policy.yaml.

Formato de `roles.yaml` (donde diga ROLES_PATH, o junto a policy.yaml; si no existe, no hay roles propios):
    roles:
      laboratorio:
        tabla: 11                                  # = VLAN; la asigna el mapper
        servicios: [virtual_library, print_server]
        acceso: [ascenso, directo, certificado]    # al menos uno

`acceso`: `ascenso` = una cuenta del portal sube un equipo autenticado como alumno; `directo` = entra por el portal desde un equipo
sin sesión; `certificado` = un equipo (802.1X) asignado a este rol. El grupo LDAP del rol es `rol_<nombre>`.
Además, la sección `ajustes` cambia los servicios de un rol de policy.yaml (docente, alumno, invitado, soporte):
    ajustes:
      alumno: {servicios: [learning_platform, virtual_library]}      # la lista COMPLETA de servicios que alcanza
Es una capa sobre la política: `aplicar()` añade los roles propios y sus reglas, y reemplaza las reglas de servicios de los roles ajustados.
No toca `admin_panel` ni `network_management` (se quedan como dice policy.yaml) ni al superadmin."""
import os
import re
from typing import Optional

import yaml

PREFIJO_GRUPO = "rol_"
NOMBRE_VALIDO = re.compile(r"^[a-z][a-z0-9]{2,15}$")
ACCESOS = ("ascenso", "directo", "certificado")
NUNCA = ("admin_panel", "network_management")          # administrar la red no se delega a un rol creado en caliente
RESERVADOS = ("docente", "alumno", "soporte", "invitado", "superadmin", "cuarentena", "profesor", "soporteti")
TABLAS_LIBRES = [t for t in list(range(11, 30)) + list(range(31, 40)) + list(range(41, 50)) if t not in (20, 45)]
ROL_BASE_DE_ASCENSO = "alumno"
EDITABLES = ("docente", "alumno", "invitado", "soporte")     # roles de policy.yaml cuyos servicios se pueden ajustar desde el panel


class RolInvalido(ValueError):
    pass


def ruta(ruta_politica: str) -> str:
    return os.getenv("ROLES_PATH") or os.path.join(os.path.dirname(os.path.abspath(ruta_politica)), "roles.yaml")


def _cargar(archivo: str) -> dict:
    if not os.path.isfile(archivo):
        return {}
    with open(archivo, encoding="utf8") as f:
        return yaml.safe_load(f) or {}


def leer(archivo: str) -> dict:
    """{nombre: {tabla, servicios, acceso}}; vacío si el archivo no existe."""
    return _cargar(archivo).get("roles") or {}


def leer_ajustes(archivo: str) -> dict:
    """{rol de policy.yaml: {servicios: [...]}}"""
    return _cargar(archivo).get("ajustes") or {}


def guardar(archivo: str, roles: Optional[dict] = None, ajustes: Optional[dict] = None) -> None:
    """Escribe lo que se pase; lo que no, se conserva tal como está en el archivo."""
    actual = _cargar(archivo)
    datos = {"roles": actual.get("roles") if roles is None else roles, "ajustes": actual.get("ajustes") if ajustes is None else ajustes}
    temporal = archivo + ".tmp"
    with open(temporal, "w", encoding="utf8") as f:
        yaml.safe_dump({k: v for k, v in datos.items() if v}, f, allow_unicode=True, sort_keys=True)
    os.replace(temporal, archivo)


def servicios_elegibles(politica: dict) -> list:
    return sorted(s for s in politica.get("services", {}) if s not in NUNCA)


def definir(politica: dict, propios: dict, nombre: str, servicios, acceso) -> dict:
    """Valida un alta (o el reemplazo de un rol propio) y devuelve la entrada, con su tabla. `politica` ya trae aplicados `propios`."""
    if not isinstance(nombre, str) or not NOMBRE_VALIDO.match(nombre):
        raise RolInvalido("el nombre debe tener de 3 a 16 letras minúsculas o números, y empezar por letra")
    if nombre not in propios and (nombre in RESERVADOS or nombre in politica.get("roles", {})
                                  or any(r.get("src") == nombre for r in politica.get("rules", []))):
        raise RolInvalido(f"«{nombre}» ya existe o está reservado")
    elegibles = servicios_elegibles(politica)
    servicios = sorted(set(servicios or []))
    if not servicios or any(s not in elegibles for s in servicios):
        raise RolInvalido("elija al menos un servicio de la lista")
    acceso = [a for a in ACCESOS if a in set(acceso or [])]
    if not acceso:
        raise RolInvalido("elija al menos una forma de acceso: " + ", ".join(ACCESOS))
    if nombre in propios:
        tabla = int(propios[nombre]["tabla"])
    else:
        usadas = {int(d.get("tabla", -1)) for d in politica.get("roles", {}).values()}
        tabla = next((t for t in TABLAS_LIBRES if t not in usadas), None)
        if tabla is None:
            raise RolInvalido("no quedan tablas libres para otro rol")
    return {"tabla": tabla, "servicios": servicios, "acceso": acceso}


def definir_ajuste(politica: dict, rol: str, servicios) -> list:
    """Valida el ajuste de servicios de un rol de policy.yaml y devuelve la lista normalizada."""
    if rol not in EDITABLES or rol not in politica.get("roles", {}) or politica["roles"][rol].get("propio"):
        raise RolInvalido("ese rol no se puede ajustar desde el panel")
    elegibles = servicios_elegibles(politica)
    servicios = sorted(set(servicios or []))
    if any(s not in elegibles for s in servicios):
        raise RolInvalido("servicio no válido: " + ", ".join(s for s in servicios if s not in elegibles))
    return servicios


def servicios_actuales(politica: dict, rol: str) -> list:
    """Servicios elegibles que el rol alcanza ahora."""
    from policy_tables import servicios_permitidos
    permitidos = servicios_permitidos(politica, politica["roles"][rol]["matriz"])
    return [s for s in servicios_elegibles(politica) if permitidos.get(s)]


def aplicar(politica: dict, propios: dict, ajustes: Optional[dict] = None) -> dict:
    """Añade los roles propios y los ajustes a una política recién cargada (la modifica y la devuelve)."""
    elegibles = set(servicios_elegibles(politica))
    for rol, d in sorted((ajustes or {}).items()):
        info = politica.get("roles", {}).get(rol)
        if rol not in EDITABLES or not info:
            continue
        matriz = info["matriz"]
        politica["rules"] = [r for r in politica.get("rules", []) if not (r.get("src") == matriz and r.get("dst") in elegibles)]
        politica["rules"] += [{"src": matriz, "dst": s, "allow": True} for s in sorted(set(d.get("servicios", []))) if s in elegibles]
        info["ajustado"] = True
    for nombre, d in sorted(propios.items()):
        if nombre in politica.get("roles", {}) or not NOMBRE_VALIDO.match(nombre):
            continue                                        # nunca pisa un rol de policy.yaml
        politica.setdefault("roles", {})[nombre] = {"matriz": nombre, "tabla": int(d["tabla"]), "propio": True,
                                                    "sin_802_1x": "certificado" not in d.get("acceso", [])}
        for s in d.get("servicios", []):
            if s in politica.get("services", {}) and s not in NUNCA:
                politica.setdefault("rules", []).append({"src": nombre, "dst": s, "allow": True})
        portal = politica.get("portal")
        acceso = d.get("acceso", [])
        if portal is None or not ({"ascenso", "directo"} & set(acceso)):
            continue
        portal.setdefault("grupos", {})[PREFIJO_GRUPO + nombre] = nombre
        if "ascenso" in acceso:
            destinos = politica.setdefault("ascenso", {}).setdefault(ROL_BASE_DE_ASCENSO, [])
            if nombre not in destinos:
                destinos.append(nombre)
        if "directo" in acceso and portal.get("login_directo") is not None and nombre not in portal["login_directo"]:
            portal["login_directo"].append(nombre)
    return politica


def rol_de_grupos_ldap(politica: dict, grupos) -> Optional[str]:
    """El rol propio con acceso por certificado que corresponde a esos grupos LDAP, o None."""
    for g in grupos or []:
        if g.startswith(PREFIJO_GRUPO):
            nombre = g[len(PREFIJO_GRUPO):]
            info = politica.get("roles", {}).get(nombre)
            if info and info.get("propio") and not info.get("sin_802_1x"):
                return nombre
    return None
