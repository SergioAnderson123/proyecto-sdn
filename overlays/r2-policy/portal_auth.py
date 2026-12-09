"""Validación del portal cautivo: usuario y contraseña contra LDAP, rol por grupo y ubicación del host en ONOS.

Funciones puras en lo posible (`rol_de_grupos`) para poder probarlas sin LDAP ni ONOS.
"""
import ipaddress
import os
import time
from typing import Iterable, Optional, Tuple

import httpx

LDAP_URL = os.getenv("LDAP_URL", "ldap://ldap:389")
LDAP_BASE = os.getenv("LDAP_BASE", "dc=example,dc=org")
LDAP_ADMIN_DN = os.getenv("LDAP_ADMIN_DN", f"cn=admin,{LDAP_BASE}")
LDAP_ADMIN_PASSWORD = os.getenv("LDAP_ADMIN_PASSWORD", "admin")   # laboratorio: ver compose.yml


def rol_de_grupos(politica: dict, grupos: Iterable[str]) -> Optional[str]:
    """Rol del primer grupo LDAP que figure en `portal.grupos` (None si ninguno: sin acceso)."""
    tabla = politica.get("portal", {}).get("grupos", {})
    for g in grupos:
        if g in tabla:
            return tabla[g]
    return None


def rol_de_panel(politica: dict, grupos: Iterable[str]) -> Optional[str]:
    """Rol del primer grupo LDAP que figure en `panel.grupos` (None si ninguno: sin acceso al panel).

    Tabla DISTINTA de `portal.grupos`: el superadmin no usa el portal cautivo (entra por 802.1X como un equipo
    mas), asi que su grupo LDAP no esta en `portal.grupos`. Pero ese mismo grupo/equipo es, por diseno, el unico
    que entra al panel con usuario y clave (ver el comentario del equipo superadmin en estructura.ldif), de modo
    que el panel necesita su propia tabla de grupo -> rol para no depender de `portal.grupos`."""
    tabla = politica.get("panel", {}).get("grupos", {})
    for g in grupos:
        if g in tabla:
            return tabla[g]
    return None


def autenticar_ldap(usuario: str, clave: str) -> Optional[list]:
    """Bind simple como el usuario; devuelve sus grupos (cn) si la clave es correcta, None si no."""
    if not usuario or not clave:                      # un bind sin clave es anónimo y "tendría éxito"
        return None
    from ldap3 import Server, Connection
    from ldap3.utils.conv import escape_filter_chars
    from ldap3.utils.dn import escape_rdn
    dn = f"uid={escape_rdn(usuario)},ou=users,{LDAP_BASE}"
    try:
        con = Connection(Server(LDAP_URL, connect_timeout=3), user=dn, password=clave, receive_timeout=3)
        if not con.bind():
            return None
        con.unbind()
        # un usuario normal no puede leer los grupos: se consultan con la cuenta de servicio (solo lectura de membresías)
        adm = Connection(Server(LDAP_URL, connect_timeout=3), user=LDAP_ADMIN_DN, password=LDAP_ADMIN_PASSWORD,
                         receive_timeout=3, auto_bind=True)
        adm.search(f"ou=groups,{LDAP_BASE}", f"(member={escape_filter_chars(dn)})", attributes=["cn"])
        grupos = [str(e.cn) for e in adm.entries]
        adm.unbind()
        return grupos
    except Exception:                                  # LDAP caído: se rechaza (cierra por defecto)
        return None


def grupos_de(usuario: str) -> list:
    """cn de los grupos LDAP de un usuario; lista vacía si LDAP no contesta."""
    from ldap3 import Server, Connection
    from ldap3.utils.conv import escape_filter_chars
    from ldap3.utils.dn import escape_rdn
    dn = f"uid={escape_rdn(usuario)},ou=users,{LDAP_BASE}"
    try:
        adm = Connection(Server(LDAP_URL, connect_timeout=3), user=LDAP_ADMIN_DN, password=LDAP_ADMIN_PASSWORD, receive_timeout=3, auto_bind=True)
        adm.search(f"ou=groups,{LDAP_BASE}", f"(member={escape_filter_chars(dn)})", attributes=["cn"])
        grupos = [str(e.cn) for e in adm.entries]
        adm.unbind()
        return grupos
    except Exception:
        return []


def usuarios_de_grupos(grupos: Iterable[str]) -> list:
    """uid de los miembros de esos grupos LDAP (cn), ordenados; lista vacía si LDAP no contesta. Solo lectura."""
    nombres = list(grupos)
    if not nombres:
        return []
    from ldap3 import Server, Connection
    from ldap3.utils.conv import escape_filter_chars
    filtro = "(|" + "".join(f"(cn={escape_filter_chars(g)})" for g in nombres) + ")"
    try:
        adm = Connection(Server(LDAP_URL, connect_timeout=3), user=LDAP_ADMIN_DN, password=LDAP_ADMIN_PASSWORD, receive_timeout=3, auto_bind=True)
        adm.search(f"ou=groups,{LDAP_BASE}", filtro, attributes=["member"])
        dns = [str(m) for e in adm.entries for m in e.member.values]
        adm.unbind()
    except Exception:                                  # LDAP caído: el panel se queda sin lista, nada más
        return []
    return sorted({dn.split(",", 1)[0].split("=", 1)[1] for dn in dns if dn.lower().startswith("uid=")})


async def ubicar_host(mac: str, onos_url: str, auth: tuple) -> Optional[Tuple[str, str]]:
    """(dpid, puerto) donde ONOS ve a la MAC, o None."""
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{onos_url}/hosts/{mac.upper()}/None", auth=auth, timeout=3.0)
            if r.status_code != 200:
                return None
            loc = r.json()["locations"][0]
            return loc["elementId"], str(loc["port"])
        except (httpx.RequestError, ValueError, KeyError, IndexError):
            return None


def elegir_mac(hosts, ip: str) -> Optional[str]:
    """MAC (en minúsculas) del ÚNICO host de ONOS que tiene esa IP; None si ninguno o si hay más de uno distinto (ambiguo: no se adivina).

    Función pura sobre la lista `hosts` de `GET /onos/v1/hosts`, para poder probarla sin ONOS."""
    macs = set()
    for h in hosts or []:
        try:
            if ip in (h.get("ipAddresses") or []):
                macs.add(h["mac"].lower())
        except (AttributeError, KeyError, TypeError):
            continue
    return macs.pop() if len(macs) == 1 else None


_HOSTS_TTL_S = float(os.getenv("PORTAL_HOSTS_TTL_S", "5"))
_hosts_cache = {"t": None, "hosts": []}      # una visita al portal pregunta la MAC varias veces: la lista de hosts se guarda unos segundos (también un fallo, para no martillear a ONOS)


async def mac_de_ip(ip: str, onos_url: str, auth: tuple, reloj=time.monotonic) -> Optional[str]:
    """MAC del equipo al que ONOS asocia esa IP, o None.

    Es lo que permite identificar a un cliente de OTRA subred (capa 3): el portal ya no es vecino de capa 2 del cliente y su tabla ARP no lo tiene, pero la app DHCP
    de ONOS registra IP, MAC y ubicación de cada concesión. La IP es la de ORIGEN de la conexión del cliente al portal (la ve el socket del portal; no es un dato del cliente).
    Si varios hosts tienen esa IP no se adivina."""
    try:
        ip = str(ipaddress.IPv4Address(str(ip).strip()))
    except ValueError:
        return None
    ahora = reloj()
    if _hosts_cache["t"] is None or ahora - _hosts_cache["t"] >= _HOSTS_TTL_S:
        hosts = []
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(f"{onos_url}/hosts", auth=auth, timeout=3.0)
                if r.status_code == 200:
                    hosts = r.json()["hosts"]
        except (httpx.RequestError, ValueError, KeyError):
            hosts = []
        _hosts_cache.update(t=ahora, hosts=hosts)
    return elegir_mac(_hosts_cache["hosts"], ip)
