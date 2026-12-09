"""ldap_admin.py: los cambios en LDAP que hace el panel: cuentas del portal y grupo de rol de un equipo.

Solo se borran las cuentas que creó el panel (llevan employeeType=panel): las de laboratorio y los equipos no se pueden borrar.
Un equipo (identidad 802.1X) es una entrada con `physicalDeliveryOfficeName` (su switch). `conectar` es inyectable para las pruebas."""
import re
from typing import Optional

import portal_auth

USUARIO_VALIDO = re.compile(r"^[a-z][a-z0-9_.-]{2,30}$")
MARCA = "panel"
GRUPOS_BASE = ("profesor", "alumno", "soporteTI", "invitado")


class ErrorLdap(ValueError):
    pass


def conectar():
    from ldap3 import Connection, Server
    return Connection(Server(portal_auth.LDAP_URL, connect_timeout=3), user=portal_auth.LDAP_ADMIN_DN,
                      password=portal_auth.LDAP_ADMIN_PASSWORD, receive_timeout=3, auto_bind=True)


def _dn_usuario(uid: str) -> str:
    return f"uid={uid},ou=users,{portal_auth.LDAP_BASE}"


def _dn_grupo(cn: str) -> str:
    return f"cn={cn},ou=groups,{portal_auth.LDAP_BASE}"


def _validar_uid(uid) -> str:
    if not isinstance(uid, str) or not USUARIO_VALIDO.match(uid):
        raise ErrorLdap("usuario no válido: de 3 a 31 caracteres, minúsculas, números, punto, guion o guion bajo")
    return uid


def _valores(entrada, atributo) -> list:
    return [str(v) for v in entrada[atributo].values] if atributo in entrada.entry_attributes else []


def _grupos(con) -> dict:
    """{cn: [dn de sus miembros]}."""
    con.search(f"ou=groups,{portal_auth.LDAP_BASE}", "(objectClass=groupOfNames)", attributes=["cn", "member"])
    return {str(e.cn): _valores(e, "member") for e in con.entries}


def _usuario(con, uid: str):
    con.search(f"ou=users,{portal_auth.LDAP_BASE}", f"(uid={uid})", attributes=["uid", "employeeType", "physicalDeliveryOfficeName"])
    return con.entries[0] if con.entries else None


def _poner_en_grupo(con, uid: str, grupo: str) -> None:
    from ldap3 import MODIFY_ADD
    dn = _dn_usuario(uid)
    miembros = _grupos(con).get(grupo)
    if miembros is None:                     # groupOfNames exige al menos un miembro: el grupo nace con el primero
        ok = con.add(_dn_grupo(grupo), ["groupOfNames"], {"cn": grupo, "member": dn})
    else:
        ok = dn in miembros or con.modify(_dn_grupo(grupo), {"member": [(MODIFY_ADD, [dn])]})
    if not ok:
        raise ErrorLdap(f"LDAP no aceptó añadir {uid} al grupo {grupo}")


def _sacar_de_grupo(con, uid: str, grupo: str) -> None:
    from ldap3 import MODIFY_DELETE
    dn = _dn_usuario(uid)
    miembros = _grupos(con).get(grupo)
    if miembros is None or dn not in miembros:
        return
    ok = con.delete(_dn_grupo(grupo)) if len(miembros) == 1 else con.modify(_dn_grupo(grupo), {"member": [(MODIFY_DELETE, [dn])]})
    if not ok:
        raise ErrorLdap(f"LDAP no aceptó sacar a {uid} del grupo {grupo} (¿es su único miembro y es un grupo fijo?)")


def crear_cuenta(uid: str, clave: str, grupo: str, conexion=None) -> None:
    from ldap3 import HASHED_SALTED_SHA
    from ldap3.utils.hashed import hashed
    _validar_uid(uid)
    if not isinstance(clave, str) or not 8 <= len(clave) <= 64:
        raise ErrorLdap("la contraseña debe tener de 8 a 64 caracteres")
    con = conexion or conectar()
    if _usuario(con, uid) is not None:
        raise ErrorLdap(f"el usuario {uid} ya existe")
    if not con.add(_dn_usuario(uid), ["inetOrgPerson"], {"uid": uid, "sn": uid, "cn": f"{uid}@example.org", "mail": f"{uid}@example.org",
                                                         "employeeType": MARCA, "userPassword": hashed(HASHED_SALTED_SHA, clave)}):
        raise ErrorLdap("LDAP no aceptó la cuenta nueva")
    _poner_en_grupo(con, uid, grupo)


def borrar_cuenta(uid: str, conexion=None) -> None:
    _validar_uid(uid)
    con = conexion or conectar()
    entrada = _usuario(con, uid)
    if entrada is None or MARCA not in _valores(entrada, "employeeType"):
        raise ErrorLdap("solo se pueden borrar las cuentas creadas desde el panel")
    for grupo, miembros in _grupos(con).items():
        if _dn_usuario(uid) in miembros:
            _sacar_de_grupo(con, uid, grupo)
    if not con.delete(_dn_usuario(uid)):
        raise ErrorLdap("LDAP no aceptó borrar la cuenta")


def listar(conexion=None) -> dict:
    """{cuentas: [{usuario, grupos}] creadas por el panel, equipos: [{usuario, grupos}] identidades 802.1X}."""
    con = conexion or conectar()
    grupos = _grupos(con)
    con.search(f"ou=users,{portal_auth.LDAP_BASE}", "(objectClass=inetOrgPerson)",
               attributes=["uid", "employeeType", "physicalDeliveryOfficeName", "roomNumber", "description"])
    cuentas, equipos = [], []
    for e in list(con.entries):
        uid = str(e.uid)
        suyos = sorted(g for g, m in grupos.items() if _dn_usuario(uid) in m)
        if MARCA in _valores(e, "employeeType"):
            cuentas.append({"usuario": uid, "grupos": suyos})
        elif _valores(e, "physicalDeliveryOfficeName") and "superadmin" not in suyos:
            equipos.append({"usuario": uid, "grupos": suyos, "switch": _valores(e, "physicalDeliveryOfficeName")[0],
                            "puerto": (_valores(e, "roomNumber") or [""])[0], "mac": (_valores(e, "description") or [""])[0].lower()})
    return {"cuentas": sorted(cuentas, key=lambda x: x["usuario"]), "equipos": sorted(equipos, key=lambda x: x["usuario"])}


def mover_equipo(uid: str, grupo: str, conexion=None) -> None:
    """Deja al equipo en UN solo grupo de rol (`grupo`: «alumno» o «rol_<nombre>»). El superadmin no se mueve."""
    _validar_uid(uid)
    con = conexion or conectar()
    entrada = _usuario(con, uid)
    if entrada is None or not _valores(entrada, "physicalDeliveryOfficeName"):
        raise ErrorLdap(f"{uid} no es un equipo con certificado")
    actuales = [g for g, m in _grupos(con).items() if _dn_usuario(uid) in m]
    if "superadmin" in actuales:
        raise ErrorLdap("el equipo superadmin no cambia de rol")
    _poner_en_grupo(con, uid, grupo)
    for g in actuales:
        if g != grupo and (g in GRUPOS_BASE or g.startswith("rol_")):
            _sacar_de_grupo(con, uid, g)


def miembros_de(grupo: str, conexion: Optional[object] = None) -> list:
    con = conexion or conectar()
    return [dn.split(",", 1)[0].split("=", 1)[1] for dn in _grupos(con).get(grupo, [])]
