"""policy_mapper.py

Controlador de Políticas Zero Trust (PDP) y Enforzador SDN para ONOS.
Implementa validaciones criptográficas, anti-spoofing y programación de flujos.
"""

import asyncio
import hmac
import os
import secrets
import time
from datetime import date, datetime
from typing import List, Optional
from fastapi import Depends, FastAPI, Header, HTTPException
import httpx
import yaml
from pydantic import BaseModel, Field
import uvicorn
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import eventos
import excepciones
import intentos
import ldap_admin
import policy_tables
import portal_auth
import roles_propios
import servicios_propios
from session_manager import ActiveSession, session_store

app = FastAPI(title="SDN Zero Trust Policy Mapper")

_PANEL_STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel_static")
if os.path.isdir(_PANEL_STATIC_DIR):
    app.mount("/panel/ui", StaticFiles(directory=_PANEL_STATIC_DIR, html=True), name="panel_ui")

# URLs y Credenciales del Controlador ONOS
ONOS_HOST = os.getenv("ONOS_HOST", "onos_controller")
ONOS_PORT = os.getenv("ONOS_PORT", "8181")
ONOS_BASE_URL = f"http://{ONOS_HOST}:{ONOS_PORT}/onos/v1"
ONOS_AAA_URL = f"http://{ONOS_HOST}:{ONOS_PORT}/onos/aaa/app/users"
ONOS_AUTH = ("onos", "rocks")
R2_MAB_URL = os.getenv("R2_MAB_URL", "http://r2-mab-vm:5001").rstrip("/")

# -----------------------------------------------------------------------------
# R2: TABLAS DE ROL (qué recursos alcanza cada rol) a partir de policy.yaml
# -----------------------------------------------------------------------------
POLITICA = policy_tables.cargar_politica()


# -----------------------------------------------------------------------------
# ROL DE UNA SESIÓN 802.1X: sale de policy.yaml, no de un if por rol (portado de topologia14-deploy)
# -----------------------------------------------------------------------------
ROLES_SOLO_PORTAL = ("invitado",)                  # no entran por 802.1X (el invitado entra por el portal): RADIUS no los manda y, si llegaran, se rechazan
NOMBRES_DE_ROL = {"soporte": "Administrador"}      # lo que muestra /sessions; el resto, el rol con mayúscula inicial


def rol_de_802_1x(politica: dict, x_rol_ldap: str):
    """(tabla, nombre) del rol que RADIUS manda en `X-Rol-LDAP`, o None si no tiene acceso por 802.1X.

    Antes eran tres `if "docente" in rol`, `"alumno"` y `"soporte"` escritos en el código: un rol nuevo (como
    `superadmin`) se rechazaba con «Rol sin acceso autorizado» aunque estuviera en LDAP, RADIUS y policy.yaml.
    Ahora la tabla (= VLAN) y el rol salen de `roles` en policy.yaml, con coincidencia EXACTA del nombre (no por
    subcadena: `superadmin` no debe casar con otro rol que lo contenga). Lo que no figura en la política se rechaza."""
    rol = (x_rol_ldap or "").strip().lower()
    info = (politica.get("roles") or {}).get(rol)
    if not info or rol in ROLES_SOLO_PORTAL or info.get("sin_802_1x"):
        return None
    return int(info["tabla"]), NOMBRES_DE_ROL.get(rol) or rol.capitalize()


async def _sincronizar_tablas(forzar: bool = False) -> dict:
    """Instala las tablas de rol donde faltan; con `forzar` las reenvía a todos los switches."""
    dpids = await policy_tables.dispositivos(ONOS_BASE_URL, ONOS_AUTH)
    if not forzar:
        dpids = await policy_tables.faltantes(POLITICA, dpids, ONOS_BASE_URL, ONOS_AUTH)
    return await policy_tables.sincronizar(POLITICA, dpids, ONOS_BASE_URL, ONOS_AUTH) if dpids else {}


async def _sincronizar_periodico() -> None:
    """Los switches pueden conectarse después de arrancar el mapper: se reintenta cada 15 s (es idempotente)."""
    while True:
        try:
            res = await _sincronizar_tablas()
            if res:
                print(f"  [R2 TABLAS] sincronizado: {res}")
        except Exception as e:  # el lazo no debe morir por un error puntual
            print(f"  [R2 TABLAS ERROR] {e}")
        await asyncio.sleep(15)


async def _expirar_sesiones_portal() -> None:
    """Cierra las sesiones del portal cuyo plazo venció: borra su flujo 40001 y deja constancia en la bitácora."""
    while True:
        await asyncio.sleep(10)
        try:
            for s in session_store.vencidas(time.time()):
                if s.base is not None:
                    await _restaurar_base(s, "vencida por tiempo")
                    continue
                session_store.remove_session(s.mac)
                await _borrar_flujos_sesion(s)
                print(f"\n[PORTAL] Sesión de {s.username} ({s.mac}) vencida; flujo eliminado")
                eventos.registrar("logout", s.username, s.mac, s.dpid, s.port, "Portal: sesión vencida por tiempo", s.rol)
        except Exception as e:  # el lazo no debe morir por un error puntual
            print(f"  [PORTAL EXPIRACION ERROR] {e}")


@app.on_event("startup")
async def _iniciar_sincronizacion() -> None:
    # Sin persistencia se mantiene el comportamiento previo. Con SESSION_STATE_FILE,
    # se restauran solo sesiones cuyo flujo 40001 sigue ADDED y coincide con MAC,
    # puerto y VLAN. Si el respaldo o ONOS no están disponibles, abortar antes de
    # borrar flujos: es más seguro esperar que desconectar usuarios a ciegas.
    if session_store._state_path:
        sesiones_guardadas = session_store.load_snapshot()
        sesiones_validas, _ = await policy_tables.flujos_de_sesion_validos(
            sesiones_guardadas, ONOS_BASE_URL, ONOS_AUTH
        )
        session_store.replace_all(sesiones_validas)
        print(f"  [R1 SESIONES] {len(sesiones_validas)}/{len(sesiones_guardadas)} restauradas tras validar sus flujos en ONOS")
        # La validación exige que el inventario 40001 de ONOS coincida exactamente
        # con el snapshot. No se ejecuta ningún DELETE en este modo de recuperación.
        n = 0
    else:
        n = await policy_tables.purgar_sesiones_huerfanas(ONOS_BASE_URL, ONOS_AUTH)
    if n:
        print(f"  [R2 SESIONES] {n} flujo(s) huérfanos eliminados al arrancar")
    asyncio.create_task(_sincronizar_periodico())
    asyncio.create_task(_expirar_sesiones_portal())
    asyncio.create_task(_vigilar_puertos_de_sesion())


class Revocacion(BaseModel):
    mac: str
    motivo: str = "R5"
    segundos: int = 300


@app.post("/sessions/revoke")
async def revocar_sesion(r: Revocacion):
    """I11 (R5): revoca la sesión de una MAC que el IDS bloqueó.

    Borra el flujo de sesión 40001 y deja la MAC en la lista negra temporal (45000) de R1 durante `segundos`, de modo que
    el usuario no recupere acceso con la misma credencial sin volver a pasar por R1 cuando termine el bloqueo."""
    mac = r.mac.lower().replace("-", ":")
    sesion = session_store.remove_session(mac)
    if not sesion:
        return {"status": "sin_sesion"}
    await _borrar_flujos_sesion(sesion)
    await inyectar_blacklist_temporal(sesion.dpid, sesion.port, sesion.mac, idle_timeout=r.segundos)
    print(f"\n[R5 -> R2] Sesión de {sesion.username} ({mac}) revocada por {r.motivo}; lista negra {r.segundos} s")
    eventos.registrar("revocado", sesion.username, mac, sesion.dpid, sesion.port,
                      f"Revocada por {r.motivo}; lista negra {r.segundos} s", sesion.rol)
    return {"status": "revocada", "usuario": sesion.username}


# Clave compartida con el agente 802.1X de los hosts. Sin ella (vacia) el endpoint de cierre de sesion queda desactivado.
AGENTE_TOKEN = os.getenv("AGENTE_TOKEN", "")


class LogoutAgente(BaseModel):
    mac: str


@app.post("/sessions/logout")
async def logout_del_agente(r: LogoutAgente, x_agente_token: str = Header(default="")):
    """Cierre de sesion avisado por el agente del host (boton Desconectar, cambio de identidad, apagado o enlace caido).

    ONOS AAA 2.7.0 procesa el EAPOL-Logoff (AUTHORIZED -> IDLE) pero NO envia Accounting-Request a RADIUS, asi que este
    aviso es el unico cierre de una sesion 802.1X. Se borra la sesion y su flujo 40001, sin lista negra (distinto de
    /sessions/revoke); si el equipo tenia un ascenso por el portal, se borra tambien (no queda ninguna sesion para esa MAC).
    Va protegido con AGENTE_TOKEN: sin clave, cualquiera podria cerrar la sesion de otro con solo conocer su MAC."""
    if not AGENTE_TOKEN or not hmac.compare_digest(x_agente_token, AGENTE_TOKEN):
        raise HTTPException(status_code=403, detail="Clave del agente invalida o endpoint desactivado")
    mac = r.mac.lower().replace("-", ":")
    sesion = session_store.get_by_mac(mac)
    if not sesion:
        return {"status": "sin_sesion"}
    if sesion.metodo != "802.1X" and sesion.base is None:
        return {"status": "no_es_802_1x"}   # las sesiones del portal tienen su propio cierre; un ascenso se cierra con el equipo
    session_store.remove_session(mac)
    await _borrar_flujos_sesion(sesion)
    print(f"\n[<<< LOGOUT] Sesión de {sesion.username} ({mac}) cerrada por el agente; flujo {sesion.flow_id} eliminado de {sesion.dpid}")
    eventos.registrar("logout", sesion.username, mac, sesion.dpid, sesion.port, "Logout avisado por el agente: flujo de sesión eliminado", sesion.rol)
    return {"status": "cerrada", "usuario": sesion.username}


# ---------------------------------------------------------------------------
# Sesiones de equipos que ya no estan: apagado forzado o enlace caido. Una sesion es permanente (flujo 40001 sin plazo), asi que sin esto quedaria
# viva para siempre y el rol seguiria abierto en ese puerto. Dos mecanismos: (1) el sondeo de presencia de la app DHCP de ONOS avisa por
# /sessions/ausente cuando un equipo deja de contestar el ARP; (2) este proceso mira los puertos de las sesiones y cierra las de un puerto sin enlace.
# ---------------------------------------------------------------------------
PRESENCIA_TOKEN = os.getenv("PRESENCIA_TOKEN", "")
PUERTO_CAIDO_VECES = int(os.getenv("PUERTO_CAIDO_VECES", "2"))            # lecturas seguidas con el puerto sin enlace antes de cerrar (evita un parpadeo)
PUERTO_REVISION_SEG = int(os.getenv("PUERTO_REVISION_SEG", "5"))
_puerto_caido_veces: dict = {}                                            # mac -> lecturas seguidas con el puerto sin enlace


async def _cerrar_por_ausencia(mac: str, motivo: str) -> dict:
    """Cierra la sesion de un equipo ausente (cualquier metodo, tambien un ascenso: no se restaura el rol base de quien ya no esta). Sin lista negra."""
    sesion = session_store.remove_session(mac)
    _puerto_caido_veces.pop(mac, None)
    if not sesion:
        return {"status": "sin_sesion"}
    await _borrar_flujos_sesion(sesion)
    print(f"\n[<<< AUSENTE] Sesión de {sesion.username} ({mac}) cerrada: {motivo}; flujo {sesion.flow_id} eliminado de {sesion.dpid}")
    eventos.registrar("logout", sesion.username, mac, sesion.dpid, sesion.port, f"Equipo ausente ({motivo}): flujo de sesión eliminado", sesion.rol)
    return {"status": "cerrada", "usuario": sesion.username}


class EquipoAusente(BaseModel):
    mac: str
    motivo: str = "sin respuesta al sondeo"


@app.post("/sessions/ausente")
async def equipo_ausente(r: EquipoAusente, x_presencia_token: str = Header(default="")):
    """La app DHCP de ONOS comprobo (ARP) que el equipo ya no esta: se cierra su sesion y su flujo 40001. Clave propia (PRESENCIA_TOKEN), distinta de la de
    los agentes de los hosts: quien controla un host no debe poder cerrar la sesion de otro. Sin clave configurada, el endpoint queda desactivado."""
    if not PRESENCIA_TOKEN or not hmac.compare_digest(x_presencia_token, PRESENCIA_TOKEN):
        raise HTTPException(status_code=403, detail="Clave de presencia invalida o endpoint desactivado")
    return await _cerrar_por_ausencia(r.mac.lower().replace("-", ":"), r.motivo[:80])


async def _puertos_sin_enlace(dpids: list) -> dict:
    """{dpid: {numero_de_puerto: habilitado}} leido de ONOS; un switch que ONOS no contesta no aparece (no se sabe nada de el)."""
    salida = {}
    async with httpx.AsyncClient() as cliente:
        for dpid in dpids:
            try:
                r = await cliente.get(f"{ONOS_BASE_URL}/devices/{dpid}/ports", auth=ONOS_AUTH, timeout=3.0)
                if r.status_code != 200:
                    continue
                salida[dpid] = {str(p.get("port")): bool(p.get("isEnabled", True)) for p in r.json().get("ports", [])}
            except Exception:
                continue
    return salida


def macs_con_puerto_caido(sesiones: list, puertos: dict, previas: dict, veces: int) -> tuple:
    """Funcion pura: de las sesiones y el estado de los puertos devuelve (macs a cerrar, nuevo contador). Un puerto cuenta como caido solo si ONOS lo lista
    y dice que no tiene enlace; un switch o puerto que ONOS no lista se ignora. Se cierra al llegar a `veces` lecturas seguidas."""
    contador, cerrar = {}, []
    for s in sesiones:
        estado = puertos.get(s.dpid, {}).get(str(s.port))
        if estado is False:
            n = previas.get(s.mac, 0) + 1
            contador[s.mac] = n
            if n >= veces:
                cerrar.append(s.mac)
    return cerrar, contador


async def _vigilar_puertos_de_sesion() -> None:
    """Cada PUERTO_REVISION_SEG mira el enlace del puerto de cada sesion; las de un puerto sin enlace (cable fuera, equipo apagado en un switch real) se cierran."""
    global _puerto_caido_veces
    while True:
        await asyncio.sleep(PUERTO_REVISION_SEG)
        try:
            sesiones = list(session_store._sessions_by_mac.values())
            if not sesiones:
                _puerto_caido_veces = {}
                continue
            puertos = await _puertos_sin_enlace(sorted({s.dpid for s in sesiones}))
            cerrar, _puerto_caido_veces = macs_con_puerto_caido(sesiones, puertos, _puerto_caido_veces, PUERTO_CAIDO_VECES)
            for mac in cerrar:
                await _cerrar_por_ausencia(mac, "puerto sin enlace")
        except Exception as e:  # el lazo no debe morir por un error puntual
            print(f"  [PUERTOS DE SESION ERROR] {e}")


class PortalLogin(BaseModel):
    usuario: str
    clave: str
    mac: str = ""        # la del ARP del portal (cliente en su mismo segmento L2); vacía con la capa 3
    ip: str = ""         # IP de origen de la conexión del cliente al portal (la ve el socket del portal); con ella se resuelve la MAC si no viene


PORTAL_TOKEN = os.getenv("PORTAL_TOKEN", "")


def _verificar_portal(token: str) -> None:
    if PORTAL_TOKEN and token != PORTAL_TOKEN:
        raise HTTPException(status_code=403, detail="Portal no autorizado")


async def _mac_del_portal(mac: str, ip: str) -> Optional[str]:
    """MAC del equipo que usa el portal: la que aporta el portal (su ARP, cliente en su mismo segmento L2) o, si no la tiene (capa 3: el cliente está detrás del
    gateway), la que ONOS asocia a la IP de origen de su conexión (hosts de la app DHCP). None si no se puede identificar. Si vienen las dos manda la MAC."""
    mac = (mac or "").strip().lower().replace("-", ":")
    if mac:
        return mac
    return await portal_auth.mac_de_ip(ip, ONOS_BASE_URL, ONOS_AUTH) if ip else None


async def _validar_ascenso(ses_mac, ses_usuario, rol_destino: str, mac: str) -> Optional[str]:
    """None si el usuario del portal puede subir la sesión de este equipo; si no, el motivo del rechazo (409).

    Condiciones, todas a la vez: la MAC tiene una sesión 802.1X sin ascenso previo; el rol base de esa sesión puede subir al rol del
    usuario (`ascenso` en policy.yaml); el usuario no tiene otra sesión; y la ubicación coincide con la de la sesión (la MAC ya
    coincide: es la de la sesión). La ubicación sale de la tabla AAA de ONOS; si ONOS no tiene al equipo autorizado se rechaza, salvo que
    `ascenso_exigir_ubicacion` sea false en policy.yaml (entonces solo se compara cuando ONOS la tiene)."""
    if ses_usuario is not None:
        return "Ya existe una sesión activa para este usuario o equipo"
    if ses_mac is None or ses_mac.metodo != "802.1X" or ses_mac.base is not None or ses_mac.mac != mac:
        return "Ya existe una sesión activa para este usuario o equipo"
    rol_base = policy_tables.rol_de_vlan(POLITICA, ses_mac.vlan)
    if not policy_tables.puede_ascender(POLITICA, rol_base, rol_destino):
        return "Este equipo no admite subir de rol con su usuario"
    # La ubicación se lee de la tabla AAA de ONOS (donde ONOS recibió el EAPOL de esa MAC), no de su tabla de hosts, a la que un host con
    # sesión 802.1X casi nunca llega: se compara con la que el Session Manager guardó al admitir la sesión.
    ubicaciones = await ubicaciones_aaa(mac)
    if ubicaciones and (ses_mac.dpid, str(ses_mac.port)) not in ubicaciones:
        return "La ubicación del equipo no coincide con la de su sesión"
    if not ubicaciones and policy_tables.ascenso_exige_ubicacion(POLITICA):
        return "ONOS no tiene al equipo autenticado en este puerto; reintente o autentique de nuevo"
    return None


async def _restaurar_base(ses: ActiveSession, motivo: str) -> None:
    """Termina un ascenso: borra el flujo del rol alto y reinstala el de la sesión 802.1X que reemplazó."""
    base = ses.base
    session_store.remove_session(ses.mac)
    await _borrar_flujos_sesion(ses)
    flow_id = await inyectar_flujo_tabla_0(base.dpid, base.port, base.mac, base.vlan)
    if not flow_id:
        print(f"  [ASCENSO ERROR] No se pudo restaurar el rol {base.rol} de {base.mac}; el equipo debe autenticar de nuevo")
        eventos.registrar("logout", ses.username, ses.mac, ses.dpid, ses.port, f"Ascenso {motivo}; no se pudo restaurar {base.rol}", ses.rol)
        return
    base.flow_id = flow_id
    base.excepcion_flow_ids = await _instalar_excepciones(base.dpid, base.mac, base.vlan, base.username)
    session_store.register_session(base)
    print(f"\n[PORTAL] Ascenso de {ses.username} ({ses.mac}) {motivo}; el equipo vuelve a {base.rol}")
    eventos.registrar("logout", ses.username, ses.mac, ses.dpid, ses.port, f"Portal: sesión {ses.rol} {motivo}; el equipo vuelve a {base.rol}", ses.rol)


# Límite de intentos fallidos del portal (requisito P5 de docs/DISENO_EXCEPCIONES_POR_SESION.md): 5 contraseñas incorrectas seguidas en 5 min bloquean la CUENTA 15 min;
# además, 15 fallas desde un mismo EQUIPO (su MAC) bloquean ese equipo, que cubre probar muchos usuarios desde un sitio. Un bloqueo rechaza también la clave correcta.
# El estado vive en la memoria del mapper (se pierde al reiniciarlo); quien falle a propósito con una cuenta ajena la bloquea (denegación de servicio acotada a 15 min). Ajustable con PORTAL_MAX_INTENTOS,
# PORTAL_MAX_INTENTOS_EQUIPO, PORTAL_VENTANA_S y PORTAL_BLOQUEO_S.
def _limite_portal(max_env: str, max_defecto: str) -> "intentos.LimiteIntentos":
    return intentos.LimiteIntentos(max_intentos=int(os.getenv(max_env, max_defecto)), ventana_s=float(os.getenv("PORTAL_VENTANA_S", "300")),
                                   bloqueo_s=float(os.getenv("PORTAL_BLOQUEO_S", "900")))


LIMITE_PORTAL_CUENTA = _limite_portal("PORTAL_MAX_INTENTOS", "5")
LIMITE_PORTAL_EQUIPO = _limite_portal("PORTAL_MAX_INTENTOS_EQUIPO", "15")


@app.post("/portal/login")
async def portal_login(p: PortalLogin, x_portal_token: str = Header(default="")):
    """Portal cautivo: valida usuario y contraseña contra LDAP e instala la sesión (mismo flujo 40001 que 802.1X).

    La MAC la aporta el portal (la lee de su tabla ARP, no del cliente), por eso el endpoint exige `X-Portal-Token` si PORTAL_TOKEN está definido."""
    _verificar_portal(x_portal_token)
    mac = await _mac_del_portal(p.mac, p.ip)
    if not mac:
        eventos.registrar("rechazado", p.usuario, "", detalle="Portal: no se pudo identificar el equipo (sin MAC en el ARP del portal y la IP no figura en los hosts de ONOS)")
        raise HTTPException(status_code=409, detail="No se pudo identificar el equipo; reintente")
    if LIMITE_PORTAL_CUENTA.is_locked(p.usuario) or LIMITE_PORTAL_EQUIPO.is_locked(mac):
        # antes de consultar LDAP: un bloqueo no deja seguir probando claves, y el mensaje es el mismo exista o no la cuenta
        eventos.registrar("rechazado", p.usuario, mac, detalle="Portal: bloqueado temporalmente por intentos fallidos")
        raise HTTPException(status_code=429, detail="Demasiados intentos fallidos; espere unos minutos e intente de nuevo")
    grupos = await asyncio.to_thread(portal_auth.autenticar_ldap, p.usuario, p.clave)
    if grupos is None:
        bloqueo = LIMITE_PORTAL_CUENTA.register_failed_attempt(p.usuario) | LIMITE_PORTAL_EQUIPO.register_failed_attempt(mac)
        eventos.registrar("rechazado", p.usuario, mac, detalle="Portal: usuario o contraseña incorrectos" + (" (bloqueo temporal activado)" if bloqueo else ""))
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    LIMITE_PORTAL_CUENTA.register_success(p.usuario)
    rol = portal_auth.rol_de_grupos(POLITICA, grupos)
    info = POLITICA["roles"].get(rol) if rol else None
    if not info:
        eventos.registrar("rechazado", p.usuario, mac, detalle="Portal: grupo LDAP sin rol de acceso")
        raise HTTPException(status_code=403, detail="Su grupo no tiene acceso")
    base = None
    ses_mac = session_store.get_by_mac(mac)
    ses_usuario = session_store.get_by_username(p.usuario)
    if ses_mac or ses_usuario:
        # ASCENSO: la MAC tiene una sesion 802.1X de un rol base y el usuario tiene un rol al que ese rol puede subir. Cualquier otra
        # combinacion sigue siendo el conflicto de siempre (409): no se relaja nada de la deteccion de suplantacion.
        motivo = await _validar_ascenso(ses_mac, ses_usuario, rol, mac)
        if motivo:
            eventos.registrar("conflicto", p.usuario, mac, detalle=f"Portal: {motivo}", rol=rol)
            raise HTTPException(status_code=409, detail=motivo)
        base = ses_mac
        dpid, port = base.dpid, base.port      # la ubicacion es la de la sesion 802.1X, ya verificada contra LDAP
    else:
        directos = policy_tables.roles_login_directo(POLITICA)
        if directos is not None and rol not in directos:
            # login directo desde un equipo sin sesion: solo los roles de `portal.login_directo`; los demas suben un equipo autenticado
            eventos.registrar("rechazado", p.usuario, mac, detalle=f"Portal: el rol {rol} solo entra desde un equipo autenticado (ascenso)", rol=rol)
            raise HTTPException(status_code=403, detail="Este usuario solo puede iniciar sesión desde un equipo ya autenticado por 802.1X")
        ubic = await portal_auth.ubicar_host(mac, ONOS_BASE_URL, ONOS_AUTH)
        if not ubic:
            eventos.registrar("rechazado", p.usuario, mac, detalle="Portal: ONOS no conoce al equipo", rol=rol)
            raise HTTPException(status_code=409, detail="No se pudo ubicar el equipo en la red; reintente")
        dpid, port = ubic
    vlan = int(info["tabla"])
    if await policy_tables.faltantes(POLITICA, [dpid], ONOS_BASE_URL, ONOS_AUTH):
        await policy_tables.sincronizar(POLITICA, [dpid], ONOS_BASE_URL, ONOS_AUTH)
    if base is not None:
        # el flujo del rol base y el nuevo tienen el mismo match (in_port + eth_src, 40001): primero se quita el base
        session_store.remove_session(mac)
        await _borrar_flujos_sesion(base)
    flow_id = await inyectar_flujo_tabla_0(dpid, port, mac, vlan)
    if not flow_id:
        if base is not None:     # no se pudo subir: el equipo conserva su rol base
            base.flow_id = await inyectar_flujo_tabla_0(base.dpid, base.port, base.mac, base.vlan)
            base.excepcion_flow_ids = await _instalar_excepciones(base.dpid, base.mac, base.vlan, base.username)
            session_store.register_session(base)
        raise HTTPException(status_code=502, detail="No se pudo instalar la sesión en el switch")
    nombre = rol.capitalize()
    excepcion_flow_ids = await _instalar_excepciones(dpid, mac, vlan, p.usuario)
    session_store.register_session(ActiveSession(username=p.usuario, mac=mac, dpid=dpid, port=port, vlan=vlan,
                                                 rol=nombre, flow_id=flow_id, metodo="Portal", base=base,
                                                 excepcion_flow_ids=excepcion_flow_ids,
                                                 expira=time.time() + policy_tables.duracion_sesion_portal(POLITICA, rol)))
    if base is not None:
        print(f"  [V] ASCENSO: {p.usuario} sube {base.username} ({base.rol}) a {nombre} en {dpid}:{port} -> tabla {base.vlan} -> {vlan}")
        eventos.registrar("admitido", p.usuario, mac, dpid, port, f"Ascenso por el portal: {base.rol} -> {nombre} (tabla {base.vlan} -> {vlan})", nombre, vlan)
    else:
        print(f"  [V] PORTAL: {p.usuario} ({rol}) en {dpid}:{port} -> tabla {vlan}")
        eventos.registrar("admitido", p.usuario, mac, dpid, port, f"Portal cautivo: tabla {vlan}", nombre, vlan)
    return {"status": "ok", "usuario": p.usuario, "rol": nombre, "tabla": vlan}


class PortalLogout(BaseModel):
    mac: str = ""
    ip: str = ""


@app.post("/portal/logout")
async def portal_logout(p: PortalLogout, x_portal_token: str = Header(default="")):
    """Cierra una sesión creada por el portal (no toca las de 802.1X)."""
    _verificar_portal(x_portal_token)
    mac = await _mac_del_portal(p.mac, p.ip)
    ses = session_store.get_by_mac(mac) if mac else None
    if not ses or ses.metodo != "Portal":
        return {"status": "sin_sesion"}
    if ses.base is not None:      # un ascenso: el equipo vuelve a su rol base
        await _restaurar_base(ses, "cerrada por el usuario")
        return {"status": "cerrada", "vuelve_a": ses.base.rol}
    session_store.remove_session(mac)
    await _borrar_flujos_sesion(ses)
    eventos.registrar("logout", ses.username, mac, ses.dpid, ses.port, "Portal: sesión cerrada por el usuario", ses.rol)
    return {"status": "cerrada"}


@app.get("/portal/estado")
async def portal_estado(mac: str = "", ip: str = "", x_portal_token: str = Header(default="")):
    """Sesión (si hay) de un equipo; el portal lo usa para mostrar «ya inició sesión». Se identifica por la MAC o, sin ella, por la IP de origen de la conexión
    del cliente (capa 3). Buscar por IP exige `X-Portal-Token` (revela qué sesión tiene esa IP); por MAC sigue como antes."""
    mac = mac.strip()
    if not mac and ip:
        _verificar_portal(x_portal_token)
        mac = await _mac_del_portal("", ip) or ""
    ses = session_store.get_by_mac(mac.lower().replace("-", ":")) if mac else None
    if not ses:
        return {"sesion": None}
    ascenso_a = []
    if ses.metodo == "802.1X" and ses.base is None:     # roles a los que una persona puede subir este equipo desde el portal
        ascenso_a = policy_tables.roles_de_ascenso(POLITICA, policy_tables.rol_de_vlan(POLITICA, ses.vlan))
    return {"sesion": {"usuario": ses.username, "rol": ses.rol, "metodo": ses.metodo, "ascenso_a": ascenso_a,
                       "base": None if not ses.base else {"usuario": ses.base.username, "rol": ses.base.rol}}}


@app.post("/policy/sync")
async def sincronizar_ahora():
    """Vuelve a instalar las tablas de rol (tras editar policy.yaml: reiniciar el mapper para recargarlo)."""
    return {"sincronizado": await _sincronizar_tablas(forzar=True)}


class RadiusAttribute(BaseModel):
    type: str
    value: List[str]


class RadiusPayload(BaseModel):
    usuario_tls: Optional[RadiusAttribute] = Field(
        alias="TLS-Client-Cert-Common-Name", default=None
    )
    usuario_externo: RadiusAttribute = Field(alias="User-Name")
    nas_ip: Optional[RadiusAttribute] = Field(
        alias="NAS-IP-Address", default=None
    )
    mac_fisica: Optional[RadiusAttribute] = Field(
        alias="Calling-Station-Id", default=None
    )
    switch_port: Optional[RadiusAttribute] = Field(
        alias="NAS-Port-Id", default=None
    )

@app.get("/events")
async def ver_eventos(limit: int = 50):
    """Bitácora de accesos (admitidos, rechazados, conflictos, logout y revocaciones), la más reciente primero."""
    return {"events": eventos.listar(limit)}


@app.get("/sessions")
async def ver_sesiones():
    """Devuelve todas las sesiones activas en el SessionManager."""
    return {
        "total_sessions": len(session_store._sessions_by_mac),
        "sessions": {
            mac: {
                "username": ses.username,
                "dpid": ses.dpid,
                "port": ses.port,
                "vlan": ses.vlan,
                "rol": ses.rol,
                "flow_id": ses.flow_id,
                "session_id": ses.session_id,
                "metodo": ses.metodo,
                "expira": ses.expira,
                "base": ses.base.username if ses.base else None,   # ascenso por el portal: sesion 802.1X del equipo que reemplaza
                "excepcion_flow_ids": ses.excepcion_flow_ids,
            }
            for mac, ses in session_store._sessions_by_mac.items()
        },
    }
# -----------------------------------------------------------------------------
# INTEGRACIÓN SADIS (Para ONOS AAA)
# -----------------------------------------------------------------------------
@app.get("/sadis/{port_id:path}")
async def sadis_dinamico(port_id: str):
    """Resuelve el DPID y el Puerto físico a partir del formato enviado por ONOS."""
    try:
        if port_id.startswith("s") and "-eth" in port_id:
            # Ejemplo: "s1-eth2" -> switch="1", port="2" -> "of:0000000000000001/2"
            partes = port_id.split("-eth")
            num_switch = partes[0].replace("s", "")
            num_port = partes[1]
            dpid_port = f"of:{num_switch.zfill(16)}/{num_port}"
        elif "/" in port_id:
            # Si ONOS ya envía "of:0000000000000001/2", lo mantenemos intacto
            dpid_port = port_id
        else:
            # Fallback si solo llega "s1" sin puerto
            num_switch = port_id.replace("s", "")
            dpid_port = f"of:{num_switch.zfill(16)}/1"

        print(f"[SADIS] Puerto consultado: {port_id} -> nasPortId: {dpid_port}")
        return {"id": port_id, "nasPortId": dpid_port, "uniTagList": []}
    except Exception:
        return {"id": port_id, "nasPortId": "of:0000000000000099/1"}


# -----------------------------------------------------------------------------
# CLIENTE ONOS REST API
# -----------------------------------------------------------------------------
# Con varios logins a la vez, cada webhook volvía a pedirle a ONOS la tabla COMPLETA de /onos/aaa/app/users por su
# cuenta (medido en el laboratorio: a partir de 5 negociaciones simultáneas ya hay varias pidiéndola dentro de la
# misma ventana de milisegundos). Se cachea esa tabla cruda un instante muy corto -AAA_CACHE_TTL_S, por defecto
# afinado en pruebas de carga- y se comparte entre todas las llamadas que caigan dentro de esa ventana: solo UNA
# de ellas hace la petición HTTP real (las demás esperan ese resultado en vez de abrir su propia conexión). El
# filtrado por usuario sigue siendo por llamada (la caché solo evita repetir la petición a ONOS, no cambia a quién
# se admite). Nunca sirve nada más viejo que el TTL: con 50 ms de margen -muy por debajo de los ~2.3 s que tarda
# un EAP-TLS completo- no hay riesgo real de resolver con un estado atrasado.
AAA_CACHE_TTL_S = float(os.getenv("AAA_CACHE_TTL_S", "0.05"))

_cache_aaa_tabla: Optional[list] = None
_cache_aaa_hasta: float = 0.0
_cache_aaa_candado = asyncio.Lock()
_cache_aaa_peticiones_reales = 0   # cuántas veces se pidió la tabla de verdad a ONOS (lo usan las pruebas/mediciones)


async def _pedir_tabla_aaa() -> list:
  """La tabla cruda de /onos/aaa/app/users, sin cachear ni filtrar."""
  global _cache_aaa_peticiones_reales
  _cache_aaa_peticiones_reales += 1
  async with httpx.AsyncClient() as client:
    try:
      response = await client.get(ONOS_AAA_URL, auth=ONOS_AUTH, timeout=2.0)
      if response.status_code == 200:
        datos = response.json()
        sesiones_aaa = (
            datos.get("users", datos.get("entries", []))
            if isinstance(datos, dict)
            else datos
        )
        return sesiones_aaa if isinstance(sesiones_aaa, list) else []
    except httpx.RequestError as e:
      print(f"[ONOS API] Error de conexión: {e}")
  return []


async def _tabla_aaa() -> list:
  """La tabla de /onos/aaa/app/users, cacheada por AAA_CACHE_TTL_S segundos (ver comentario arriba)."""
  global _cache_aaa_tabla, _cache_aaa_hasta
  ahora = time.monotonic()
  if _cache_aaa_tabla is not None and ahora < _cache_aaa_hasta:
    return _cache_aaa_tabla
  async with _cache_aaa_candado:
    ahora = time.monotonic()
    if _cache_aaa_tabla is not None and ahora < _cache_aaa_hasta:
      return _cache_aaa_tabla   # alguien más ya la refrescó mientras esperábamos el candado
    _cache_aaa_tabla = await _pedir_tabla_aaa()
    _cache_aaa_hasta = time.monotonic() + AAA_CACHE_TTL_S
    return _cache_aaa_tabla


async def candidatos_onos(username_externo: str) -> List[dict]:
  """Todas las ubicaciones (dpid, puerto) donde ONOS AAA tiene a `username_externo` negociando ahora mismo.

  FreeRADIUS no recibe Calling-Station-Id ni NAS-Port-Id en el Access-Request que arma el AAA de ONOS (no son
  configurables en esta versión), así que el webhook no sabe por sí solo desde qué puerto físico llama cada vez
  que se invoca; tiene que volver a preguntarle a ONOS (o leer la tabla cacheada en `_tabla_aaa`). ONOS sí
  distingue los puertos internamente (un subscriberId "dpid/puerto" por negociación), así que si aquí aparece más
  de una ubicación para el MISMO usuario, hay dos negociaciones físicas a la vez con la misma identidad (nadie
  legítimo se conecta por dos puertos a la vez): es quien llama (`auth_webhook`) el que decide, con la ubicación
  fija de LDAP, cuál de las dos es la real, en vez de que esta función adivine."""
  sesiones_aaa = await _tabla_aaa()
  por_ubicacion: dict = {}   # (dpid, puerto) -> mejor candidato visto en esa ubicación

  for sesion in reversed(sesiones_aaa):
    if isinstance(sesion, dict) and sesion.get("username") == username_externo:
      # La ubicación real la da `connectPoint` ("of:<dpid>/<puerto>"): es donde ONOS recibió el EAPOL. El
      # `subscriberId` es lo que respondió SADIS, y SADIS solo recibe el NOMBRE del puerto ("ens5", "s1-eth2"), que en
      # una red con switches reales se repite entre switches; por eso solo se usa si ONOS no entrega `connectPoint`.
      punto = str(sesion.get("connectPoint", "") or "")
      subscriber_id = punto if "/" in punto else sesion.get("subscriberId", "")
      port = subscriber_id.split("/")[-1] if "/" in subscriber_id else "1"
      dpid = subscriber_id.rsplit("/", 1)[0] if "/" in subscriber_id else "of:0000000000000001"
      mac_onos = sesion.get("macAddress", "").strip().lower()
      estado = str(sesion.get("state", sesion.get("authState", ""))).upper()

      info = {
          "dpid": dpid,
          "port": str(port),
          "mac_onos": mac_onos,
          "username_onos": sesion.get("username", ""),
          "state": estado,
      }

      clave = (dpid, str(port))
      previo = por_ubicacion.get(clave)
      # por ubicación nos quedamos con la negociación activa (PENDING/START); si no hay, la más reciente
      if previo is None or "PENDING" in estado or "START" in estado:
        if previo is None or not ("PENDING" in previo["state"] or "START" in previo["state"]):
          por_ubicacion[clave] = info

  return list(por_ubicacion.values())


async def ubicaciones_aaa(mac: str) -> List[tuple]:
  """(dpid, puerto) de cada entrada AUTORIZADA de la tabla AAA de ONOS para esa MAC (lista vacía si ONOS no la tiene autorizada).

  Es la fuente de la ubicación para el ascenso por el portal: un equipo con sesión 802.1X siempre figura ahí. Una entrada que no está
  AUTHORIZED (IDLE tras un EAPOL-Logoff, UNAUTHORIZED, pendiente) no cuenta: el equipo ya no está autenticado para ONOS."""
  ubicaciones: List[tuple] = []
  for entrada in await _tabla_aaa():
    if not isinstance(entrada, dict) or str(entrada.get("macAddress", "")).strip().lower() != mac:
      continue
    estado = str(entrada.get("state", entrada.get("authState", ""))).upper()
    if "AUTHORIZED" not in estado or "UNAUTHORIZED" in estado:
      continue
    punto = str(entrada.get("connectPoint", "") or "")
    if "/" not in punto:
      punto = str(entrada.get("subscriberId", "") or "")
    if "/" not in punto:
      continue
    dpid, puerto = punto.rsplit("/", 1)
    if (dpid, puerto) not in ubicaciones:
      ubicaciones.append((dpid, puerto))
  return ubicaciones


_candados_por_usuario: dict = {}   # identidad_onos -> asyncio.Lock
VENTANA_ALERTA_CLON_S = 600
_alertas_clon: dict = {}   # (usuario, dpid, puerto, mac) -> cuándo se avisó por última vez


def _negociando_ahora(candidato: dict) -> bool:
    """True si la entrada de AAA está a medio negociar (PENDING_STATE / STARTED_STATE): es la que está llamando al webhook.
    AUTHORIZED_STATE, UNAUTHORIZED_STATE o IDLE_STATE son restos de una negociación anterior."""
    estado = str(candidato.get("state", "")).upper()
    return "PENDING" in estado or "START" in estado


def _alerta_clon_pendiente(usuario: str, ubicacion: dict) -> bool:
    """True (y lo anota) si de esa ubicación no se avisó dentro de la ventana: evita repetir el evento en cada reautenticación."""
    clave = (usuario.lower(), ubicacion["dpid"], ubicacion["port"], ubicacion["mac_onos"])
    ahora = time.monotonic()
    if clave in _alertas_clon and ahora - _alertas_clon[clave] < VENTANA_ALERTA_CLON_S:
        return False
    _alertas_clon[clave] = ahora
    return True


def _candado_de(identidad_onos: str) -> asyncio.Lock:
  """Un candado por identidad (no global): dos negociaciones del MISMO usuario se resuelven una tras otra (así se
  puede comparar sus ubicaciones sin que una pise a la otra), pero usuarios distintos se siguen autenticando en
  paralelo sin esperarse."""
  candado = _candados_por_usuario.get(identidad_onos)
  if candado is None:
    candado = asyncio.Lock()
    _candados_por_usuario[identidad_onos] = candado
  return candado


P_EAPOL_PUERTO = 50000   # sobre la sesion (40001), la lista negra (45000) y la regla propia de ONOS AAA (40000)


async def inyectar_eapol_en_puerto(client, dpid: str, port: str) -> None:
    """Todo el EAPOL de un puerto con sesion sube al controlador (Prio 50000, mapa de overlays/prioridades.yaml).

    Sin esta regla, el flujo de sesion (40001: in_port + eth_src) captura TAMBIEN las tramas EAPOL del host ya autenticado y
    las manda a la tabla de rol, que las descarta: el EAPOL-Logoff y el EAPOL-Start de una reautenticacion nunca llegan a ONOS
    AAA (que instala su regla a 40000). El host espera 60 s y falla, y la sesion no se limpia al desconectarse."""
    payload = {
        "priority": P_EAPOL_PUERTO,
        "timeout": 0,
        "isPermanent": True,
        "deviceId": dpid,
        "tableId": 0,
        "treatment": {"instructions": [{"type": "OUTPUT", "port": "CONTROLLER"}]},
        "selector": {"criteria": [{"type": "IN_PORT", "port": int(port)}, {"type": "ETH_TYPE", "ethType": "0x888e"}]},
    }
    try:
        resp = await client.post(f"{ONOS_BASE_URL}/flows/{dpid}", json=payload, auth=ONOS_AUTH, timeout=2.0)
        if resp.status_code in [200, 201]:
            print(f"  [TCAM] Regla EAPOL Prio {P_EAPOL_PUERTO} en {dpid}:{port} (el EAPOL del host llega siempre a ONOS)")
        else:
            print(f"  [TCAM ERROR] Regla EAPOL: ONOS respondio {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"  [TCAM ERROR] Regla EAPOL: {e}")


async def inyectar_flujo_tabla_0(
    dpid: str, port: str, mac: str, vlan_id: int
) -> Optional[str]:
    """Inyecta la regla Prio 40001 en Tabla 0:

    Match: in_port + eth_src -> push_vlan -> goto_table de rol (R1 + R2).
    """
    flow_payload = {
        "priority": 40001,
        "timeout": 0,
        "isPermanent": True,
        "deviceId": dpid,
        "tableId": 0,
        "treatment": {
            "instructions": [
                {
                    "type": "L2MODIFICATION",
                    "subtype": "VLAN_PUSH",
                    "ethernetType": "0x8100",
                },
                {
                    "type": "L2MODIFICATION",
                    "subtype": "VLAN_ID",
                    "vlanId": vlan_id,
                },
                {"type": "TABLE", "tableId": vlan_id},  # Salto a Tabla de Rol
            ]
        },
        "selector": {
            "criteria": [
                {"type": "IN_PORT", "port": int(port)},
                {"type": "ETH_SRC", "mac": mac.lower()},
            ]
        },
    }

    url = f"{ONOS_BASE_URL}/flows/{dpid}"
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.post(
                url, json=flow_payload, auth=ONOS_AUTH, timeout=2.0
            )
            if resp.status_code in [200, 201]:
                location = resp.headers.get("Location", "")
                flow_id = location.split("/")[-1] if location else "active_flow"
                print(
                    f"  [TCAM] Flujo Prio 40001 inyectado exitosamente en {dpid}. Flow ID: {flow_id}"
                )
                await inyectar_eapol_en_puerto(client, dpid, port)
                return flow_id
            print(f"  [TCAM ERROR] ONOS respondió {resp.status_code}: {resp.text}")
        except Exception as e:
            print(f"  [TCAM ERROR] Error inyectando flujo: {e}")
    return None


async def inyectar_blacklist_temporal(
    dpid: str, port: str, mac: str, idle_timeout: int = 300
) -> None:
    """Inyecta regla de descarte en hardware ante ataques o intrusiones (Prio 45000)."""
    flow_payload = {
        "priority": 45000,
        "timeout": idle_timeout,
        "isPermanent": False,
        "deviceId": dpid,
        "tableId": 0,
        "treatment": {"instructions": [{"type": "NOACTION"}]},  # DROP
        "selector": {
            "criteria": [
                {"type": "IN_PORT", "port": int(port)},
                {"type": "ETH_SRC", "mac": mac.lower()},
            ]
        },
    }
    url = f"{ONOS_BASE_URL}/flows/{dpid}"
    async with httpx.AsyncClient() as client:
        try:
            await client.post(
                url, json=flow_payload, auth=ONOS_AUTH, timeout=2.0
            )
            print(
                f"  [BLACKLIST] Regla DROP Prio 45000 aplicada a MAC {mac} en {dpid}:{port} por {idle_timeout}s"
            )
        except Exception as e:
            print(f"  [BLACKLIST ERROR] No se pudo inyectar lista negra: {e}")


async def eliminar_flujo_onos(dpid: str, flow_id: str) -> None:
    """Elimina una regla de flujo específica en ONOS."""
    if not flow_id or flow_id == "active_flow":
        return
    url = f"{ONOS_BASE_URL}/flows/{dpid}/{flow_id}"
    async with httpx.AsyncClient() as client:
        try:
            await client.delete(url, auth=ONOS_AUTH, timeout=2.0)
            print(f"  [TCAM] Flujo {flow_id} eliminado de {dpid}")
        except Exception as e:
            print(f"  [TCAM ERROR] Fallo al eliminar flujo {flow_id}: {e}")


async def inyectar_flujo(dpid: str, flow_payload: dict) -> Optional[str]:
    """POST genérico de un flujo ya armado a ONOS (lo usan las excepciones por cuenta del panel); devuelve su flow_id."""
    url = f"{ONOS_BASE_URL}/flows/{dpid}"
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.post(url, json=flow_payload, auth=ONOS_AUTH, timeout=2.0)
            if resp.status_code in [200, 201]:
                location = resp.headers.get("Location", "")
                return location.split("/")[-1] if location else "active_flow"
            print(f"  [TCAM ERROR] Flujo de excepción: ONOS respondió {resp.status_code}: {resp.text}")
        except Exception as e:
            print(f"  [TCAM ERROR] Flujo de excepción: {e}")
    return None


async def _instalar_excepciones(dpid: str, mac: str, vlan: int, username: str) -> List[str]:
    """Instala, para esta sesión, los flujos de las excepciones por cuenta que tenga (`excepciones.py`, portado de
    topologia14-deploy). Devuelve sus flow_id (vacío si la cuenta no tiene ninguna excepción vigente, o si su rol no
    las admite); se guardan en `ActiveSession.excepcion_flow_ids` para poder borrarlos junto con el flujo principal."""
    rol = policy_tables.rol_de_vlan(POLITICA, vlan)
    if rol is None:
        return []
    servicios = excepciones.excepciones_de(POLITICA, username, rol, datetime.now())
    if not servicios:
        return []
    flow_ids = []
    for flujo in excepciones.flujos_excepcion(POLITICA, dpid, vlan, mac, servicios):
        fid = await inyectar_flujo(dpid, flujo)
        if fid:
            flow_ids.append(fid)
    return flow_ids


async def _borrar_flujos_sesion(ses: ActiveSession) -> None:
    """Borra el flujo principal de una sesión y, si tiene, sus excepciones por cuenta."""
    await eliminar_flujo_onos(ses.dpid, ses.flow_id)
    for fid in ses.excepcion_flow_ids:
        await eliminar_flujo_onos(ses.dpid, fid)


# -----------------------------------------------------------------------------
# WEBHOOK PRINCIPAL (EAP-TLS - R1 y R2)
# -----------------------------------------------------------------------------
@app.post("/webhook")
async def auth_webhook(
    payload: RadiusPayload,
    x_rol_ldap: str = Header(default="Sin Rol"),
    x_mac_ldap: str = Header(default=""),
    x_dpid_ldap: str = Header(default=""),  # DPID estático autorizado
    x_port_ldap: str = Header(default=""),  # Puerto estático autorizado
):
    identidad_ldap = payload.usuario_tls.value[0]
    identidad_onos = payload.usuario_externo.value[0]
    mac_esperada = x_mac_ldap.lower().strip()

    print(
        f"\n[>>>] EVALUANDO POLÍTICA ZERO TRUST: {identidad_ldap} ({x_rol_ldap})"
    )

    # Candado por usuario (no global): si el MISMO usuario negocia por dos puertos a la vez, se resuelve una
    # llamada completa antes de empezar la otra, para poder comparar sus ubicaciones sin pisarse; otros usuarios
    # siguen autenticando en paralelo sin esperar por este candado.
    async with _candado_de(identidad_onos):
        # 1. Obtener TODAS las ubicaciones donde ONOS ve a esta identidad negociando ahora mismo
        candidatos = await candidatos_onos(identidad_onos)
        if not candidatos:
            eventos.registrar("rechazado", identidad_ldap, mac_esperada, detalle="Sesión EAP no encontrada en ONOS AAA", rol=x_rol_ldap)
            raise HTTPException(
                status_code=403, detail="Sesion EAP no encontrada en ONOS AAA"
            )

        datos_onos = candidatos[0]
        activos = [c for c in candidatos if _negociando_ahora(c)]
        if len(candidatos) > 1 and len(activos) == 1:
            # ONOS AAA no borra las entradas AUTHORIZED de negociaciones anteriores (la del dueño, o la de una copia ya rechazada),
            # así que en la tabla aparecen varias ubicaciones aunque solo UNA esté negociando ahora. Visto en vivo (11-dic): con h2
            # desconectada, un clon por otro puerto hacía que la ubicación fija de LDAP (la de h2) "ganara" y se admitiera una
            # sesión fantasma en un puerto donde nadie estaba, bloqueando además al que sí negociaba. Si solo una está en
            # PENDING/START, esa es la que llama: se evalúa como cualquier negociación (MAC, ubicación, sesión) y las demás se
            # tratan como restos de AAA, sin bloquearlas ni darles sesión.
            datos_onos = activos[0]
            for resto in candidatos:
                if resto is activos[0] or not _alerta_clon_pendiente(identidad_ldap, resto):
                    continue
                eventos.registrar("conflicto", identidad_ldap, resto["mac_onos"], resto["dpid"], resto["port"],
                                  f"Entrada anterior de AAA en {resto['dpid']}:{resto['port']}; se evalúa solo la negociación en curso "
                                  f"({datos_onos['dpid']}:{datos_onos['port']}); sin bloqueo", x_rol_ldap)
        elif len(candidatos) > 1:
            # La misma identidad negocia por más de un puerto a la vez: con MAC clonada no hay forma de saber,
            # solo por el paquete, cuál de las dos llamadas es la física legítima. Se usa la ubicación fija de
            # LDAP como referencia (no depende de qué llamada se está procesando) para decidir cuál ganar y
            # rechazar cada una de las demás por su cuenta, con su propio motivo, en vez de un error compartido.
            ganador = next((c for c in candidatos if x_dpid_ldap and x_port_ldap
                            and c["dpid"] == x_dpid_ldap and c["port"] == str(x_port_ldap)), None)
            if not ganador:
                # Sin ubicación fija en LDAP para este usuario no hay con qué decidir: no se admite a nadie.
                ubicaciones = ", ".join(f"{u['dpid']}:{u['port']}" for u in candidatos)
                print(f"  [ALERTA DE SEGURIDAD] {identidad_ldap} negociando EAP en más de un puerto a la vez, sin ubicación fija en LDAP para decidir: {ubicaciones}")
                eventos.registrar("conflicto", identidad_ldap, mac_esperada,
                                  detalle=f"Misma identidad en varios puertos a la vez ({ubicaciones}); sin ubicación fija en LDAP para resolverlo", rol=x_rol_ldap)
                raise HTTPException(
                    status_code=409,
                    detail="Conflicto de seguridad: la misma identidad está negociando en más de un puerto a la vez",
                )
            sesion_del_ganador = session_store.get_by_username(identidad_ldap)
            ya_resuelto = (sesion_del_ganador is not None and sesion_del_ganador.dpid == ganador["dpid"]
                          and str(sesion_del_ganador.port) == ganador["port"])
            if not ya_resuelto:
                # primera vez que se ve esta ambigüedad: se rechaza cada ubicación que no ganó, por su cuenta
                for otro in candidatos:
                    if otro is ganador:
                        continue
                    print(f"  [ALERTA DE SEGURIDAD] {identidad_ldap} también negociando en {otro['dpid']}:{otro['port']} "
                          f"(se esperaba {x_dpid_ldap}:{x_port_ldap}); posible clonación")
                    _alerta_clon_pendiente(identidad_ldap, otro)   # ya se avisa aquí: la segunda llamada no lo repite
                    await inyectar_blacklist_temporal(otro["dpid"], otro["port"], otro["mac_onos"], idle_timeout=600)
                    eventos.registrar("conflicto", identidad_ldap, otro["mac_onos"], otro["dpid"], otro["port"],
                                      f"Ubicación no autorizada ({otro['dpid']}:{otro['port']}); se esperaba {x_dpid_ldap}:{x_port_ldap}. Posible clonación; lista negra 600 s",
                                      x_rol_ldap)
            else:
                # Sesión ya resuelta y la identidad sigue (o vuelve a estar) en otro puerto: puede ser la segunda llamada de la misma
                # negociación, una entrada antigua del AAA o un certificado copiado usado después. RADIUS no dice desde dónde llama,
                # así que no se bloquea a nadie, pero queda registrado (una vez cada `VENTANA_ALERTA_CLON_S` por ubicación).
                for otro in candidatos:
                    if otro is ganador or not _alerta_clon_pendiente(identidad_ldap, otro):
                        continue
                    print(f"  [ALERTA DE SEGURIDAD] {identidad_ldap} con sesión en {ganador['dpid']}:{ganador['port']} aparece también "
                          f"en {otro['dpid']}:{otro['port']} ({otro['mac_onos']}); no se bloquea")
                    eventos.registrar("conflicto", identidad_ldap, otro["mac_onos"], otro["dpid"], otro["port"],
                                      f"Certificado usado también en {otro['dpid']}:{otro['port']} con sesión activa en {ganador['dpid']}:{ganador['port']} "
                                      "(posible copia, o entrada antigua del controlador); sin acceso y sin lista negra", x_rol_ldap)
            datos_onos = ganador

        mac_fisica = datos_onos["mac_onos"]
        dpid = datos_onos["dpid"]
        port = datos_onos["port"]
        return await _procesar_webhook(identidad_ldap, mac_esperada, mac_fisica, dpid, port, x_rol_ldap, x_dpid_ldap, x_port_ldap)


def _registrar_acceso_servicios(identidad_ldap: str, mac: str, dpid: str, port: str, rol_nombre: str, rol_clave: str, vlan: int) -> None:
    """Trazabilidad R2 (identidad -> servicios): además del 'admitido' (acceso a la red), deja en /events qué
    servicios críticos puede y no puede alcanzar este rol, ya que los contadores OpenFlow de la tabla de rol no
    distinguen usuario ni servicio por sí solos. No reemplaza esos contadores: los complementa con la decisión.
    `rol_clave` es la clave de POLITICA["roles"] (minúsculas); `rol_nombre` es solo el nombre de display para el evento."""
    if rol_clave not in POLITICA["roles"]:
        return
    matriz = POLITICA["roles"][rol_clave]["matriz"]
    permitidos = policy_tables.servicios_permitidos(POLITICA, matriz)
    otorgados = sorted(s for s, ok in permitidos.items() if ok)
    denegados = sorted(s for s, ok in permitidos.items() if not ok)
    detalle = f"permitidos: {', '.join(otorgados) or '(ninguno)'} | denegados: {', '.join(denegados) or '(ninguno)'}"
    eventos.registrar("acceso_servicios", identidad_ldap, mac, dpid, port, detalle, rol_nombre, vlan)


async def _procesar_webhook(identidad_ldap: str, mac_esperada: str, mac_fisica: str, dpid: str, port: str,
                            x_rol_ldap: str, x_dpid_ldap: str, x_port_ldap: str) -> dict:
    """El resto de la política (validación de MAC, sesión duplicada, ubicación y asignación de rol), ya con una
    única ubicación física resuelta."""

    # -------------------------------------------------------------------------
    # VALIDACIÓN 1: Coincidencia de Hardware en LDAP (1. vs 1.2 Usuario Externo)
    # -------------------------------------------------------------------------
    if mac_esperada and mac_esperada != mac_fisica:
        print(
            f"  [X] RECHAZO: Usuario Externo. MAC registrada ({mac_esperada}) != MAC física ({mac_fisica})"
        )
        await inyectar_blacklist_temporal(
            dpid, port, mac_fisica, idle_timeout=300
        )
        eventos.registrar("rechazado", identidad_ldap, mac_fisica, dpid, port,
                          f"MAC registrada {mac_esperada} distinta de la física; lista negra 300 s", x_rol_ldap)
        raise HTTPException(
            status_code=403, detail="Device Binding Failed: MAC no coincide"
        )
    # -------------------------------------------------------------------------
    # BIFURCACIÓN: ¿Ya existe una sesión activa para esta MAC física?
    # -------------------------------------------------------------------------
    sesion_activa = session_store.get_by_username(
        identidad_ldap
    ) or session_store.get_by_mac(mac_fisica)

    # Un ascenso por el portal reemplaza la sesion del equipo por la de una persona. Si el PROPIO equipo (misma identidad, MAC, switch y
    # puerto que la sesion base) vuelve a autenticar, no es una suplantacion: se anula el ascenso y se sigue como un equipo sin sesion.
    # Cualquier otra identidad en esa MAC sigue cayendo en el conflicto de abajo.
    if sesion_activa is not None and sesion_activa.base is not None:
        b = sesion_activa.base
        if (b.username.lower() == identidad_ldap.lower() and b.mac == mac_fisica
                and b.dpid == dpid and str(b.port) == str(port)):
            session_store.remove_session(sesion_activa.mac)
            await _borrar_flujos_sesion(sesion_activa)
            eventos.registrar("logout", sesion_activa.username, mac_fisica, dpid, port,
                              f"El equipo reautenticó por 802.1X: se anula el ascenso a {sesion_activa.rol}", sesion_activa.rol)
            sesion_activa = None

    if sesion_activa:
        if (sesion_activa.dpid == dpid and str(sesion_activa.port) == str(port) and sesion_activa.mac == mac_fisica
                and sesion_activa.username.lower() == identidad_ldap.lower()):
            # Es la MISMA sesión que ya está instalada (reintento o segunda llamada de la misma negociación que
            # ya ganó la resolución de ambigüedad), no un conflicto nuevo: se confirma sin volver a bloquear nada.
            print(f"  [=] {identidad_ldap} ya tiene esta misma sesión activa en {dpid}:{port}; se confirma sin reprocesar")
            return {
                "Tunnel-Type": "VLAN",
                "Tunnel-Medium-Type": "IEEE-802",
                "Tunnel-Private-Group-Id": str(sesion_activa.vlan),
                "Reply-Message": "Acceso Zero Trust Autorizado",
            }
        # CASO A: Ya existe una sesión activa EN OTRA UBICACIÓN -> Intento de clonación / suplantación
        print(
            f"  [ALERTA DE SEGURIDAD] MAC Spoofing / Conflicto de sesión detectado para {identidad_ldap} ({mac_fisica})."
        )
        await inyectar_blacklist_temporal(dpid, port, mac_fisica, idle_timeout=600)
        eventos.registrar("conflicto", identidad_ldap, mac_fisica, dpid, port,
                          "Usuario o MAC con sesión activa (posible suplantación); lista negra 600 s", x_rol_ldap)
        raise HTTPException(
            status_code=409,
            detail="Conflicto de seguridad: El usuario o MAC ya posee una sesión activa",
        )
    else:
        # CASO B: No hay sesión previa -> Se valida la ubicación asignada en LDAP
        if x_dpid_ldap and x_port_ldap:
            if dpid != x_dpid_ldap or str(port) != str(x_port_ldap):
                print(
                    f"  [X] RECHAZO: Ubicación física no autorizada. Esperado {x_dpid_ldap}:{x_port_ldap} -> Real: {dpid}:{port}"
                )
                eventos.registrar("rechazado", identidad_ldap, mac_fisica, dpid, port,
                                  f"Ubicación no autorizada: esperado {x_dpid_ldap}:{x_port_ldap}", x_rol_ldap)
                raise HTTPException(
                    status_code=403,
                    detail="Acceso restringido: Puerto físico no asignado",
                )
    # -------------------------------------------------------------------------
    # ASIGNACIÓN DE POLÍTICA Y ROL (R1 -> R2)
    # -------------------------------------------------------------------------
    asignado = rol_de_802_1x(POLITICA, x_rol_ldap)
    if asignado is None:
        # RADIUS solo nombra los grupos fijos: un equipo asignado a un rol propio está en el grupo LDAP `rol_<nombre>`
        grupos = await asyncio.to_thread(portal_auth.grupos_de, identidad_ldap.split("@")[0])
        propio = roles_propios.rol_de_grupos_ldap(POLITICA, grupos)
        if propio:
            x_rol_ldap, asignado = propio, rol_de_802_1x(POLITICA, propio)
    if asignado is None:
        print("  [X] RECHAZO: Rol institucional sin permisos")
        eventos.registrar("rechazado", identidad_ldap, mac_fisica, dpid, port, "Rol institucional sin permisos", x_rol_ldap)
        raise HTTPException(status_code=403, detail="Rol sin acceso autorizado")
    vlan_final, rol_nombre = asignado   # la VLAN es la tabla del rol en policy.yaml (10 docente, 20 alumno, 40 soporte, 45 superadmin; la 30 queda para IoT/MAB)
    rol_clave = (x_rol_ldap or "").strip().lower()   # misma normalización que rol_de_802_1x: la clave real en POLITICA["roles"], no el nombre de display

    # R2: las tablas de rol deben existir antes de que el flujo de sesión mande tráfico a ellas
    if await policy_tables.faltantes(POLITICA, [dpid], ONOS_BASE_URL, ONOS_AUTH):
        await policy_tables.sincronizar(POLITICA, [dpid], ONOS_BASE_URL, ONOS_AUTH)

    # Inyección de regla en hardware en Tabla 0
    flow_id = await inyectar_flujo_tabla_0(dpid, port, mac_fisica, vlan_final)
    excepcion_flow_ids = await _instalar_excepciones(dpid, mac_fisica, vlan_final, identidad_ldap)

    # Registro en el gestor de sesiones
    session_store.register_session(
        ActiveSession(
            username=identidad_ldap,
            mac=mac_fisica,
            dpid=dpid,
            port=port,
            vlan=vlan_final,
            rol=rol_nombre,
            flow_id=flow_id,
            excepcion_flow_ids=excepcion_flow_ids,
        )
    )

    print(
        f"  [V] APROBADO: {identidad_ldap} asignado a VLAN {vlan_final} (Tabla {vlan_final})"
    )
    eventos.registrar("admitido", identidad_ldap, mac_fisica, dpid, port, f"VLAN {vlan_final}, tabla {vlan_final}", rol_nombre, vlan_final)
    _registrar_acceso_servicios(identidad_ldap, mac_fisica, dpid, port, rol_nombre, rol_clave, vlan_final)

    return {
        "Tunnel-Type": "VLAN",
        "Tunnel-Medium-Type": "IEEE-802",
        "Tunnel-Private-Group-Id": str(vlan_final),
        "Reply-Message": "Acceso Zero Trust Autorizado",
    }


# -----------------------------------------------------------------------------
# WEBHOOK DE DESCONEXIÓN / LOGOUT (Cascade Revocation)
# -----------------------------------------------------------------------------
import ldap3

class MabRequest(BaseModel):
    mac: str
    deviceId: str
    port: str

@app.post("/api/mab-request")
async def mab_request(datos: MabRequest):
    mac = datos.mac.lower().strip()
    dpid = datos.deviceId
    port = str(datos.port)

    try:
        servidor = ldap3.Server("ldap", port=389, connect_timeout=5)
        conexion = ldap3.Connection(
            servidor,
            user="cn=admin,dc=example,dc=org",
            password="admin",
            auto_bind=True,
            receive_timeout=5,
        )
        try:
            encontrado = conexion.search(
                "ou=devices,dc=example,dc=org",
                "(objectClass=inetOrgPerson)",
                attributes=["uid", "description"],
            )
            if not encontrado and conexion.result.get("result") != 0:
                raise RuntimeError(f"Consulta LDAP falló: {conexion.result}")
            identidad = next(
                (
                    str(registro.uid)
                    for registro in conexion.entries
                    if str(registro.description).lower().strip() == mac
                ),
                None,
            )
        finally:
            conexion.unbind()
    except Exception as exc:
        print(f"[MAB] LDAP no disponible: {exc}")
        raise HTTPException(status_code=503, detail="Consulta LDAP fallida")

    if identidad is None:
        print(f"[MAB] MAC no registrada; delegando a R2 MAB VM: {mac}")
        try:
            async with httpx.AsyncClient(timeout=8) as cliente:
                respuesta = await cliente.post(
                    f"{R2_MAB_URL}/api/mab-request",
                    json={
                        "mac": mac,
                        "deviceId": dpid,
                        "port": port,
                    },
                )

            return JSONResponse(
                status_code=respuesta.status_code,
                content=respuesta.json(),
            )

        except httpx.RequestError as exc:
            print(f"[MAB] R2 MAB VM no disponible: {exc}")
            raise HTTPException(
                status_code=503,
                detail="R2 MAB VM no disponible",
            )

    if session_store.is_spoofing(mac, dpid, port):
        print(f"[MAB] Conflicto de ubicación para {mac} en {dpid}:{port}")
        raise HTTPException(status_code=409, detail="MAC activa en otro puerto")

    sesion = session_store.get_by_mac(mac)
    if sesion is not None:
        if sesion.rol != "IoT" or sesion.vlan != 30:
            raise HTTPException(status_code=409, detail="MAC ya tiene una sesión de otro rol")
        return {
            "status": "FOUND", "mac": mac, "deviceId": dpid,
            "port": port, "identity": identidad, "vlan": 30,
            "session": "EXISTING", "flow_id": sesion.flow_id,
        }

    # Solo dispositivos IoT registrados en LDAP pueden obtener VLAN 30.
    flow_id = await inyectar_flujo_tabla_0(dpid, port, mac, 30)
    if flow_id is None:
        raise HTTPException(status_code=502, detail="ONOS no confirmó el flujo VLAN 30")

    session_store.register_session(
        ActiveSession(
            username=identidad, mac=mac, dpid=dpid, port=port,
            vlan=30, rol="IoT", flow_id=flow_id,
        )
    )
    print(f"[MAB] Autorizado IoT {mac} en VLAN 30; flujo={flow_id}")
    return {
        "status": "FOUND", "mac": mac, "deviceId": dpid,
        "port": port, "identity": identidad, "vlan": 30,
        "flow_id": flow_id,
    }



# -----------------------------------------------------------------------------
# PANEL DE ADMINISTRACIÓN (solo el rol superadmin: policy.yaml -> roles.superadmin / portal.grupos)
# -----------------------------------------------------------------------------
# El panel es la propia SPA estática en /panel/ui (panel_static/): llama a estos endpoints con el token de
# /panel/login. No reusa PORTAL_TOKEN ni AGENTE_TOKEN (esos son secretos compartidos con un servicio de confianza en
# el plano de datos); aquí entra una PERSONA con su usuario y contraseña de LDAP, igual que en el portal cautivo.
PANEL_TOKEN_DURACION_S = int(os.getenv("PANEL_TOKEN_DURACION_S", "3600"))
_panel_tokens: dict = {}   # token -> {"usuario": str, "expira": float}


class PanelLogin(BaseModel):
    usuario: str
    clave: str


@app.post("/panel/login")
async def panel_login(p: PanelLogin):
    """Login del panel de administración: valida contra LDAP y exige que el grupo resuelva al rol `superadmin`."""
    grupos = await asyncio.to_thread(portal_auth.autenticar_ldap, p.usuario, p.clave)
    if grupos is None:
        eventos.registrar("rechazado", p.usuario, detalle="Panel: usuario o contraseña incorrectos")
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    rol = portal_auth.rol_de_panel(POLITICA, grupos)
    if rol != "superadmin":
        eventos.registrar("rechazado", p.usuario, detalle="Panel: su grupo LDAP no es superadmin", rol=rol or "")
        raise HTTPException(status_code=403, detail="Solo el grupo superadmin entra al panel de administración")
    token = secrets.token_urlsafe(32)
    _panel_tokens[token] = {"usuario": p.usuario, "expira": time.time() + PANEL_TOKEN_DURACION_S}
    eventos.registrar("admitido", p.usuario, detalle="Panel: sesión de administración iniciada", rol="superadmin")
    return {"token": token, "usuario": p.usuario, "expira_en": PANEL_TOKEN_DURACION_S}


def _verificar_panel(authorization: str = Header(default="")) -> str:
    """Dependencia de FastAPI: usuario del token del panel, o 401 si falta, es inválido o venció."""
    token = authorization[7:] if authorization.lower().startswith("bearer ") else authorization
    datos = _panel_tokens.get(token)
    if not datos or datos["expira"] <= time.time():
        _panel_tokens.pop(token, None)
        raise HTTPException(status_code=401, detail="Sesión de panel inválida o vencida; inicie sesión de nuevo")
    return datos["usuario"]


@app.post("/panel/logout")
async def panel_logout(authorization: str = Header(default="")):
    token = authorization[7:] if authorization.lower().startswith("bearer ") else authorization
    _panel_tokens.pop(token, None)
    return {"status": "cerrada"}


@app.get("/panel/sessions")
async def panel_sessions(usuario_panel: str = Depends(_verificar_panel)):
    return await ver_sesiones()


@app.get("/panel/events")
async def panel_events(limit: int = 50, usuario_panel: str = Depends(_verificar_panel)):
    return await ver_eventos(limit)


@app.get("/panel/excepciones")
async def panel_ver_excepciones(usuario_panel: str = Depends(_verificar_panel)):
    """La sección `excepciones` vigente (roles que admiten excepción, servicios no excepcionables y la lista de
    cuentas) y el catálogo de servicios, para llenar el formulario del panel."""
    sec = POLITICA.get("excepciones") or {"roles": list(excepciones.ROLES_POR_DEFECTO),
                                          "no_excepcionables": list(excepciones.NO_EXCEPCIONABLES_POR_DEFECTO), "lista": []}
    grupos = [g for g, rol in ((POLITICA.get("portal") or {}).get("grupos") or {}).items() if rol in sec["roles"]]
    return {
        "cuentas": await asyncio.to_thread(portal_auth.usuarios_de_grupos, grupos),   # a quién se le puede dar una excepción
        "roles": sec["roles"], "no_excepcionables": excepciones.no_excepcionables_efectivos(POLITICA, sec["no_excepcionables"]),
        "ya_del_rol": _servicios_de_los_roles(sec["roles"]),   # lo que esas cuentas ya alcanzan sin excepción
        "lista": [{"usuario": e["usuario"], "servicios": e["servicios"], "motivo": e["motivo"],
                  "hasta": e["hasta"].isoformat() if e["hasta"] else None} for e in sec["lista"]],
        "services": sorted(POLITICA.get("services", {}).keys()),
    }


def _servicios_de_los_roles(roles) -> list:
    """Servicios con IP que TODOS esos roles ya tienen permitidos por la matriz."""
    conjuntos = [{s for s, ok in policy_tables.servicios_permitidos(POLITICA, POLITICA["roles"][r]["matriz"]).items() if ok}
                 for r in roles if r in POLITICA.get("roles", {})]
    comunes = set.intersection(*conjuntos) if conjuntos else set()
    return sorted(comunes & set(POLITICA.get("services", {})))


def _ruta_excepciones() -> str:
    return excepciones.ruta_excepciones(policy_tables.POLICY_PATH)


def _leer_excepciones_bruto() -> dict:
    ruta = _ruta_excepciones()
    if not os.path.isfile(ruta):
        return {}
    with open(ruta, encoding="utf8") as f:
        return yaml.safe_load(f) or {}


def _escribir_excepciones_bruto(datos: dict) -> None:
    with open(_ruta_excepciones(), "w", encoding="utf8") as f:
        yaml.safe_dump(datos, f, allow_unicode=True, sort_keys=False)


async def _recargar_politica_y_refrescar_sesion(usuario_destino: str) -> None:
    """Recarga POLITICA desde disco (policy.yaml + policy.local.yaml + excepciones.yaml) y, si `usuario_destino`
    tiene una sesión activa ahora mismo, reinstala sus flujos de excepción con el valor nuevo: no hace falta
    reiniciar el mapper, a diferencia de un cambio de rol en policy.yaml (que sí cambia la forma de la tabla, no
    solo una excepción puntual)."""
    global POLITICA
    POLITICA = policy_tables.cargar_politica()
    ses = session_store.get_by_username(usuario_destino)
    if ses is None:
        return
    for fid in ses.excepcion_flow_ids:
        await eliminar_flujo_onos(ses.dpid, fid)
    ses.excepcion_flow_ids = await _instalar_excepciones(ses.dpid, ses.mac, ses.vlan, usuario_destino)


class ExcepcionUsuario(BaseModel):
    servicios: List[str]
    motivo: str
    hasta: Optional[str] = None   # "AAAA-MM-DD"; None = no vence (hasta MAX_DIAS_HASTA no aplica, ver excepciones.validar)


@app.post("/panel/excepciones/{usuario_destino}")
async def panel_set_excepcion(usuario_destino: str, e: ExcepcionUsuario, usuario_panel: str = Depends(_verificar_panel)):
    """Da de alta (o reemplaza entera) la excepción de una cuenta puntual: los servicios que esta sesión no tiene
    abren por `motivo`, hasta la fecha `hasta` (opcional). Solo las cuentas de los roles en `excepciones.roles`
    (`docente` por defecto: una excepción es para una PERSONA, nunca para la identidad de un equipo como `alumno01`).

    Se valida entera contra `policy.yaml` (`excepciones.validar`, `alta=True`: un `hasta` ya pasado es un error aquí,
    a diferencia de cuando se carga al arrancar) y se persiste en excepciones.yaml (no se versiona). Si la cuenta
    tiene sesión activa, se reinstala de inmediato en el switch (ver `_recargar_politica_y_refrescar_sesion`)."""
    datos = _leer_excepciones_bruto()
    datos.setdefault("roles", list(excepciones.ROLES_POR_DEFECTO))
    u = excepciones.normalizar_usuario(usuario_destino)
    lista = [x for x in datos.get("lista", []) if excepciones.normalizar_usuario(x.get("usuario")) != u]
    nueva = {"usuario": usuario_destino, "servicios": e.servicios, "motivo": e.motivo}
    if e.hasta:
        nueva["hasta"] = e.hasta
    lista.append(nueva)
    datos["lista"] = lista
    try:
        excepciones.validar(POLITICA, datos, date.today(), alta=True)
    except excepciones.ExcepcionesInvalidas as exc:
        raise HTTPException(status_code=400, detail="; ".join(exc.errores))
    _escribir_excepciones_bruto(datos)
    await _recargar_politica_y_refrescar_sesion(usuario_destino)
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: excepción de {usuario_destino} -> {e.servicios} ({e.motivo})", rol="superadmin")
    return {"status": "ok", "usuario": usuario_destino, "excepciones": POLITICA.get("excepciones", {})}


@app.delete("/panel/excepciones/{usuario_destino}")
async def panel_borrar_excepcion(usuario_destino: str, usuario_panel: str = Depends(_verificar_panel)):
    """Quita la excepción de una cuenta (vuelve a lo que diga, solamente, el permiso genérico de su rol)."""
    datos = _leer_excepciones_bruto()
    u = excepciones.normalizar_usuario(usuario_destino)
    datos["lista"] = [x for x in datos.get("lista", []) if excepciones.normalizar_usuario(x.get("usuario")) != u]
    _escribir_excepciones_bruto(datos)
    await _recargar_politica_y_refrescar_sesion(usuario_destino)
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: quita la excepción de {usuario_destino}", rol="superadmin")
    return {"status": "ok", "usuario": usuario_destino}


# ------------------------------------------------------------------ roles propios, cuentas del portal y equipos (panel)
def _ruta_roles() -> str:
    return roles_propios.ruta(policy_tables.POLICY_PATH)


def _ruta_servicios() -> str:
    return servicios_propios.ruta(policy_tables.POLICY_PATH)


def _grupo_de_rol(rol: str) -> Optional[str]:
    """Grupo LDAP donde va una cuenta o un equipo de ese rol (None si el panel no puede asignarlo)."""
    fijos = {"docente": "profesor", "invitado": "invitado", "alumno": "alumno"}
    if rol in fijos:
        return fijos[rol]
    return roles_propios.PREFIJO_GRUPO + rol if (POLITICA.get("roles", {}).get(rol) or {}).get("propio") else None


async def _ldap(funcion, *args):
    """Ejecuta una operación de ldap_admin fuera del lazo de eventos y traduce sus errores a HTTP."""
    try:
        return await asyncio.to_thread(funcion, *args)
    except ldap_admin.ErrorLdap as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"  [PANEL LDAP ERROR] {type(e).__name__}: {e}")
        raise HTTPException(status_code=502, detail="LDAP no respondió")


async def _cerrar_sesiones_de(usuario: str, motivo: str) -> int:
    """Cierra las sesiones de esa cuenta o equipo (también el ascenso montado sobre él). Sin lista negra."""
    nombres = {usuario.lower(), f"{usuario.lower()}@example.org"}
    cerradas = 0
    for ses in list(session_store._sessions_by_mac.values()):
        suya = ses.username.lower() in nombres
        sobre_el = ses.base is not None and ses.base.username.lower() in nombres
        if not (suya or sobre_el):
            continue
        if suya and ses.base is not None:
            await _restaurar_base(ses, motivo)
        else:
            session_store.remove_session(ses.mac)
            await _borrar_flujos_sesion(ses)
            eventos.registrar("logout", ses.username, ses.mac, ses.dpid, ses.port, f"Panel: {motivo}", ses.rol)
        cerradas += 1
    return cerradas


async def _rehacer_tablas(tablas) -> None:
    """Borra los flujos de R2 de esas tablas de rol y reinstala lo que la política pida ahora (una sola sincronización)."""
    tablas = {int(t) for t in tablas}
    if not tablas:
        return
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{ONOS_BASE_URL}/flows/application/{policy_tables.APP_ID}", auth=ONOS_AUTH, timeout=5.0)
            viejos = [f for f in (r.json().get("flows", []) if r.status_code == 200 else []) if int(f.get("tableId", -1)) in tablas]
        except (httpx.RequestError, ValueError):
            viejos = []
    for f in viejos:
        await eliminar_flujo_onos(f["deviceId"], f["id"])
    await _sincronizar_tablas(forzar=True)


async def _rehacer_tabla(tabla: int) -> None:
    """Borra los flujos de R2 de la tabla de un rol y reinstala los que la política pida ahora (la sincronización solo añade)."""
    await _rehacer_tablas({tabla})


class RolPropio(BaseModel):
    servicios: List[str]
    acceso: List[str]


class CuentaNueva(BaseModel):
    usuario: str
    clave: str
    rol: str


class RolDeEquipo(BaseModel):
    rol: str


@app.get("/panel/roles")
async def panel_roles(usuario_panel: str = Depends(_verificar_panel)):
    """Roles propios, servicios que se les pueden dar, cuentas creadas por el panel y equipos con certificado."""
    propios = roles_propios.leer(_ruta_roles())
    datos = await _ldap(ldap_admin.listar)
    # solo los equipos atados a un switch que existe: LDAP trae también identidades de otra topología (Mininet)
    reales = set(await policy_tables.dispositivos(ONOS_BASE_URL, ONOS_AUTH))
    if reales:
        datos["equipos"] = [e for e in datos["equipos"] if e["switch"] in reales]
    portal = [r for r in ("docente", "invitado") if r in POLITICA["roles"]] + sorted(
        n for n, d in propios.items() if {"ascenso", "directo"} & set(d["acceso"]))
    base = [{"rol": r, "tabla": int(POLITICA["roles"][r]["tabla"]), "servicios": roles_propios.servicios_actuales(POLITICA, r),
             "ajustado": bool(POLITICA["roles"][r].get("ajustado"))} for r in roles_propios.EDITABLES if r in POLITICA["roles"]]
    return {"base": base, "roles": [dict(d, nombre=n) for n, d in sorted(propios.items())],
            "servicios": roles_propios.servicios_elegibles(POLITICA), "accesos": list(roles_propios.ACCESOS),
            "roles_cuenta": portal, "roles_equipo": ["alumno"] + sorted(n for n, d in propios.items() if "certificado" in d["acceso"]),
            "cuentas": datos["cuentas"], "equipos": datos["equipos"]}


@app.post("/panel/roles/{nombre}")
async def panel_guardar_rol(nombre: str, r: RolPropio, usuario_panel: str = Depends(_verificar_panel)):
    """Crea o reemplaza un rol propio y rehace su tabla en los switches."""
    global POLITICA
    propios = roles_propios.leer(_ruta_roles())
    try:
        propios[nombre] = roles_propios.definir(POLITICA, propios, nombre, r.servicios, r.acceso)
    except roles_propios.RolInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    roles_propios.guardar(_ruta_roles(), propios)
    POLITICA = policy_tables.cargar_politica()
    await _rehacer_tabla(propios[nombre]["tabla"])
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: rol {nombre} -> {propios[nombre]['servicios']} ({', '.join(propios[nombre]['acceso'])})", rol="superadmin")
    return {"status": "ok", "rol": dict(propios[nombre], nombre=nombre)}


@app.delete("/panel/roles/{nombre}")
async def panel_borrar_rol(nombre: str, usuario_panel: str = Depends(_verificar_panel)):
    global POLITICA
    propios = roles_propios.leer(_ruta_roles())
    if nombre not in propios:
        raise HTTPException(status_code=404, detail="Ese rol no existe o no se creó desde el panel")
    usado_por = await _ldap(ldap_admin.miembros_de, roles_propios.PREFIJO_GRUPO + nombre)
    if usado_por:
        raise HTTPException(status_code=409, detail="Antes borre sus cuentas y devuelva sus equipos: " + ", ".join(usado_por))
    tabla = int(propios.pop(nombre)["tabla"])
    for ses in list(session_store._sessions_by_mac.values()):
        if ses.vlan == tabla:
            await _cerrar_sesiones_de(ses.username.split("@")[0], f"se borró el rol {nombre}")
    roles_propios.guardar(_ruta_roles(), propios)
    POLITICA = policy_tables.cargar_politica()
    await _rehacer_tabla(tabla)
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: borra el rol {nombre}", rol="superadmin")
    return {"status": "ok"}


@app.post("/panel/roles-base/{rol}")
async def panel_ajustar_rol(rol: str, r: RolPropio, usuario_panel: str = Depends(_verificar_panel)):
    """Cambia los servicios de un rol de policy.yaml (`r.servicios` es la lista completa; `acceso` no se usa) y rehace su tabla."""
    global POLITICA
    try:
        servicios = roles_propios.definir_ajuste(POLITICA, rol, r.servicios)
    except roles_propios.RolInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    ajustes = roles_propios.leer_ajustes(_ruta_roles())
    ajustes[rol] = {"servicios": servicios}
    roles_propios.guardar(_ruta_roles(), ajustes=ajustes)
    POLITICA = policy_tables.cargar_politica()
    await _rehacer_tabla(int(POLITICA["roles"][rol]["tabla"]))
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: servicios del rol {rol} -> {servicios}", rol="superadmin")
    return {"status": "ok", "rol": rol, "servicios": servicios}


@app.delete("/panel/roles-base/{rol}")
async def panel_restaurar_rol(rol: str, usuario_panel: str = Depends(_verificar_panel)):
    """Quita el ajuste: el rol vuelve a lo que diga policy.yaml."""
    global POLITICA
    ajustes = roles_propios.leer_ajustes(_ruta_roles())
    if ajustes.pop(rol, None) is None:
        raise HTTPException(status_code=404, detail="Ese rol no tiene ajustes")
    roles_propios.guardar(_ruta_roles(), ajustes=ajustes)
    POLITICA = policy_tables.cargar_politica()
    await _rehacer_tabla(int(POLITICA["roles"][rol]["tabla"]))
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: el rol {rol} vuelve a policy.yaml", rol="superadmin")
    return {"status": "ok", "rol": rol}


@app.get("/policy/propios")
async def politica_propios():
    """Lo que el panel guardó (roles propios y ajustes): lo necesita el comparador de flujos del panel. Solo lectura, sin datos de personas."""
    return {"roles": roles_propios.leer(_ruta_roles()), "ajustes": roles_propios.leer_ajustes(_ruta_roles()),
            "servicios": servicios_propios.leer(_ruta_servicios())}


class ServicioPropio(BaseModel):
    ip: str
    tcp: int
    acceso: List[str]


@app.get("/panel/servicios")
async def panel_servicios(usuario_panel: str = Depends(_verificar_panel)):
    """Servicios propios (ya desplegados en algún host, registrados desde el panel) y los roles a los que se les puede dar acceso."""
    propios = servicios_propios.leer(_ruta_servicios())
    return {"servicios": [dict(d, nombre=n) for n, d in sorted(propios.items())],
            "roles": servicios_propios.roles_elegibles(POLITICA)}


@app.post("/panel/servicios/{nombre}")
async def panel_guardar_servicio(nombre: str, s: ServicioPropio, usuario_panel: str = Depends(_verificar_panel)):
    """Registra (o reemplaza) un servicio ya desplegado y rehace las tablas de los roles con acceso. No levanta nada:
    el servicio debe existir ya en esa ip/puerto; esto solo le dice a R2 que existe y quién puede llegar a él."""
    global POLITICA
    propios = servicios_propios.leer(_ruta_servicios())
    try:
        propios[nombre] = servicios_propios.definir(POLITICA, propios, nombre, s.ip, s.tcp, s.acceso)
    except servicios_propios.ServicioInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    servicios_propios.guardar(_ruta_servicios(), propios)
    POLITICA = policy_tables.cargar_politica()
    tablas = {int(POLITICA["roles"][r]["tabla"]) for r in propios[nombre]["acceso"] if r in POLITICA["roles"]}
    await _rehacer_tablas(tablas)
    eventos.registrar("admitido", usuario_panel,
                       detalle=f"Panel: servicio {nombre} ({s.ip}:{s.tcp}) -> {propios[nombre]['acceso']}", rol="superadmin")
    return {"status": "ok", "servicio": dict(propios[nombre], nombre=nombre)}


@app.delete("/panel/servicios/{nombre}")
async def panel_borrar_servicio(nombre: str, usuario_panel: str = Depends(_verificar_panel)):
    global POLITICA
    propios = servicios_propios.leer(_ruta_servicios())
    if nombre not in propios:
        raise HTTPException(status_code=404, detail="Ese servicio no existe o no se creó desde el panel")
    acceso = propios.pop(nombre)["acceso"]
    servicios_propios.guardar(_ruta_servicios(), propios)
    POLITICA = policy_tables.cargar_politica()
    tablas = {int(POLITICA["roles"][r]["tabla"]) for r in acceso if r in POLITICA["roles"]}
    await _rehacer_tablas(tablas)
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: borra el servicio {nombre}", rol="superadmin")
    return {"status": "ok"}


@app.get("/policy/efectiva")
async def politica_efectiva():
    """Roles y matriz de permisos tal como los aplica el mapper AHORA (policy.yaml más lo hecho desde el panel), para la pestaña Políticas."""
    p = POLITICA
    usados = sorted({r["dst"] for r in p["rules"]} | set(p["services"]))
    roles = [{"rol": r, "matriz": d["matriz"], "tabla": int(d["tabla"]), "propio": bool(d.get("propio")), "ajustado": bool(d.get("ajustado"))} for r, d in p["roles"].items()]
    matriz = {m: {s: policy_tables.servicios_permitidos(p, m).get(s) for s in usados} for m in sorted({r["matriz"] for r in roles})}
    return {"roles": roles, "matriz": matriz}


@app.get("/policy/esperados/{dpid:path}")
async def politica_esperados(dpid: str):
    """Los flujos que R2 instalaría en ese switch con la política de AHORA (incluye roles propios y ajustes): el panel los compara con los de ONOS sin depender de una foto."""
    return {"dpid": dpid, "flujos": policy_tables.flujos_dispositivo(POLITICA, dpid)}


@app.get("/policy/por-rol")
async def politica_por_rol():
    """Las reglas de la tabla de cada rol, como las instala un switch de acceso (el primero de `portal.switches`)."""
    acceso = ((POLITICA.get("portal") or {}).get("switches") or ["of:0000000000000000"])[0]
    return {"dpid": acceso, "roles": {r: policy_tables.flujos_tabla_rol(POLITICA, acceso, r, int(d["tabla"])) for r, d in POLITICA["roles"].items()}}


@app.post("/panel/cuentas")
async def panel_crear_cuenta(c: CuentaNueva, usuario_panel: str = Depends(_verificar_panel)):
    """Cuenta del portal para docente, invitado o un rol propio con acceso por portal. La clave va a LDAP con hash y no se registra."""
    propio = (roles_propios.leer(_ruta_roles()).get(c.rol) or {}).get("acceso", [])
    grupo = _grupo_de_rol(c.rol) if c.rol in ("docente", "invitado") or {"ascenso", "directo"} & set(propio) else None
    if grupo is None:
        raise HTTPException(status_code=400, detail="Ese rol no admite cuentas del portal")
    await _ldap(ldap_admin.crear_cuenta, c.usuario, c.clave, grupo)
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: crea la cuenta {c.usuario} ({c.rol})", rol="superadmin")
    return {"status": "ok", "usuario": c.usuario}


@app.delete("/panel/cuentas/{usuario}")
async def panel_borrar_cuenta(usuario: str, usuario_panel: str = Depends(_verificar_panel)):
    await _ldap(ldap_admin.borrar_cuenta, usuario)
    await _cerrar_sesiones_de(usuario, "se borró la cuenta")
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: borra la cuenta {usuario}", rol="superadmin")
    return {"status": "ok"}


@app.post("/panel/equipos/{usuario}")
async def panel_rol_de_equipo(usuario: str, r: RolDeEquipo, usuario_panel: str = Depends(_verificar_panel)):
    """Asigna a un equipo con certificado un rol propio, o lo devuelve a alumno. Su sesión se cierra: debe volver a conectar."""
    propio = (roles_propios.leer(_ruta_roles()).get(r.rol) or {}).get("acceso", [])
    if r.rol != "alumno" and "certificado" not in propio:
        raise HTTPException(status_code=400, detail="Ese rol no admite equipos con certificado")
    await _ldap(ldap_admin.mover_equipo, usuario, _grupo_de_rol(r.rol))
    cerradas = await _cerrar_sesiones_de(usuario, f"cambió al rol {r.rol}")
    eventos.registrar("admitido", usuario_panel, detalle=f"Panel: el equipo {usuario} pasa al rol {r.rol}", rol="superadmin")
    return {"status": "ok", "usuario": usuario, "rol": r.rol, "sesiones_cerradas": cerradas}


@app.get("/panel/devices")
async def panel_devices(usuario_panel: str = Depends(_verificar_panel)):
    """Switches disponibles en ONOS, para elegir cuál mirar en la vista de validación visual."""
    return {"devices": await policy_tables.dispositivos(ONOS_BASE_URL, ONOS_AUTH)}


@app.get("/panel/flows/{dpid:path}")
async def panel_flows(dpid: str, usuario_panel: str = Depends(_verificar_panel)):
    """Validación visual: los flujos de R2 que ONOS tiene instalados en este switch junto a los que deberían estar
    según policy.yaml (`policy_tables.flujos_dispositivo`), para que el panel los compare uno a uno en vez de
    confiar a ciegas en que `policy.yaml` describe lo que de verdad hay en el switch."""
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{ONOS_BASE_URL}/flows/{dpid}", auth=ONOS_AUTH, timeout=3.0)
            todos = r.json().get("flows", []) if r.status_code == 200 else []
        except (httpx.RequestError, ValueError):
            todos = []
    # El REST de ONOS da `appId` como texto; se admite tambien la forma {"name": ...}
    reales = [f for f in todos
              if (f["appId"].get("name") if isinstance(f.get("appId"), dict) else f.get("appId")) == policy_tables.APP_ID]
    esperados = policy_tables.flujos_dispositivo(POLITICA, dpid)
    return {"dpid": dpid, "reales": reales, "esperados": esperados,
            "total_reales": len(reales), "total_esperados": len(esperados)}


if __name__ == "__main__":
    uvicorn.run("policy_mapper:app", host="0.0.0.0", port=5000, reload=True)
