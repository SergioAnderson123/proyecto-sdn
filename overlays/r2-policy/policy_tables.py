"""policy_tables.py

R2: instala en los switches las reglas que deciden QUÉ recursos puede alcanzar cada rol.

El flujo de sesión (prioridad 40001, tabla 0) ya manda el tráfico de un usuario autenticado a la tabla de su rol
(10 docente, 20 alumno). Este módulo llena esas tablas a partir de `policy.yaml`:

  * tabla de rol : ARP -> salida; por cada servicio permitido, ip_dst + tcp_dst -> salida; el resto, DROP (prioridad 0).
  * puertos de confianza (servidores, troncales): tabla 0, prioridad 40001 -> salida, para que el tráfico de regreso
    no pase por las tablas de rol ni por el ARP->controlador de R1.

"Salida" (`_salida`/`_normal`) es, por defecto, `OUTPUT NORMAL` (switch L2 clásico: aprende y, si no conoce el destino,
inunda — ahí vive el riesgo de lazos sin STP). Con `reenvio: proactivo` en policy.yaml (fase E, docs/DISENO_FASE_E.md),
es `goto_table:60`, donde el vigilante (R2/policy/vigilante.py, portado de proyecto-sdn-t14) ya instaló los flujos
unicast de un árbol de expansión sobre la topología viva: nunca inunda, así que no puede formar un lazo. `reenvio`
también acepta una lista de switches por su nombre corto (`reenvio: core-1,core-2,borde`, los de `plan_arboles.NOMBRES`):
solo esos van a la tabla 60, el resto sigue en NORMAL — así se activa por etapas sin tocar todo de una vez.

Al salir hacia la red se quita la etiqueta VLAN (VLAN_POP): los hosts no hablan 802.1Q.
Las funciones `flujos_*` son puras (sin red) para poder probarlas; `sincronizar` las envía a ONOS por REST.
"""
import os
import json
from datetime import date
from typing import Dict, List, Optional

import httpx
import yaml

import excepciones
import roles_propios
import servicios_propios

try:
    from plan_arboles import NOMBRES as _NOMBRES_SWITCHES   # dpid -> nombre corto (core-1, acc-1, borde...); opcional
except ImportError:
    _NOMBRES_SWITCHES = {}

POLICY_PATH = os.getenv(
    "POLICY_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "policy.yaml")
)
APP_ID = "org.campus.r2"
PRIO_ROL = 30000        # reglas permitidas dentro de una tabla de rol
PRIO_CONFIANZA = 40001  # sobre el ARP/EAPOL->controlador de R1 (40000)
PRIO_PORTAL_ARP = 40002      # ARP de quien no tiene sesión: R1 lo manda solo al controlador (40000) y sin resolver no hay TCP hacia el portal
PRIO_PORTAL_RETORNO = 40002  # reescritura de la respuesta del portal: sobre el flujo de confianza de la troncal (40001)
PRIO_PORTAL = 35000          # tráfico al portal y desvío del HTTP; bajo la sesión (40001): con sesión nunca se desvía
PRIO_DHCP = 40500            # DHCP del cliente (UDP 68 -> 67) al controlador: sobre la sesión (40001), si no la tabla de rol lo descarta; bajo la lista negra
PRIO_CUARENTENA = 1000       # todo lo que no tiene sesión ni otra regla: a la tabla de cuarentena (solo ARP y portal)
PRIO_LLDP_REFUERZO = 40100   # LLDP/BDDP sobre la confianza (40001): ver flujos_lldp
TABLA_CUARENTENA = 99        # tabla/VLAN de cuarentena si policy.yaml no dice otra


def _fusionar(base: dict, extra: dict) -> dict:
    """Pone `extra` sobre `base`: un diccionario se mezcla clave por clave (un nivel), el resto se reemplaza."""
    for clave, valor in extra.items():
        if isinstance(valor, dict) and isinstance(base.get(clave), dict):
            base[clave] = {**base[clave], **valor}
        else:
            base[clave] = valor
    return base


def cargar_politica(ruta: Optional[str] = None) -> dict:
    """policy.yaml más, si existe junto a él, policy.local.yaml: lo propio de un despliegue (por ejemplo los puertos de confianza y el
    portal de un slice de VNRT, que genera `slice.py portal`). El archivo local no se versiona y pisa lo del policy.yaml del repositorio."""
    ruta = ruta or POLICY_PATH
    with open(ruta, encoding="utf8") as f:
        p = yaml.safe_load(f) or {}
    local = os.path.splitext(ruta)[0] + ".local.yaml"
    if os.path.isfile(local):
        with open(local, encoding="utf8") as f:
            _fusionar(p, yaml.safe_load(f) or {})
    for clave in ("roles", "services", "trusted", "rules"):
        p.setdefault(clave, {} if clave != "rules" else [])
    archivo_roles = roles_propios.ruta(ruta)
    roles_propios.aplicar(p, roles_propios.leer(archivo_roles), roles_propios.leer_ajustes(archivo_roles))   # roles y ajustes hechos desde el panel (roles.yaml)
    archivo_servicios = servicios_propios.ruta(ruta)
    servicios_propios.aplicar(p, servicios_propios.leer(archivo_servicios))   # servicios dados de alta desde el panel (servicios.yaml)
    # Excepciones por cuenta (excepciones.py): su propio archivo junto a policy.yaml. Si no existe, no hay excepciones y la política
    # queda igual que antes. Si existe y está mal, se rechaza ENTERA (ExcepcionesInvalidas): nunca una política a medias.
    datos = excepciones.leer(excepciones.ruta_excepciones(ruta))
    if datos is not None:
        p["excepciones"] = excepciones.validar(p, datos, date.today())
    return p


PRIO_SESION = 40001     # flujo de sesión del Policy Mapper: in_port + eth_src -> push_vlan + goto_table


def es_flujo_de_sesion(flujo: dict) -> bool:
    """Flujo de sesión de un usuario (tabla 0, prioridad 40001, con ETH_SRC); no los de confianza (sin ETH_SRC)."""
    return (flujo.get("priority") == PRIO_SESION and flujo.get("tableId") == 0
            and any(c.get("type") == "ETH_SRC" for c in flujo.get("selector", {}).get("criteria", [])))


def duracion_sesion_portal(politica: dict, rol: str) -> int:
    """Segundos que dura una sesión del portal para un rol (`portal.duracion_s`; 8 h si no se configura)."""
    d = politica.get("portal", {}).get("duracion_s", {})
    return int(d.get(rol, d.get("default", 28800)))


def rol_de_vlan(politica: dict, vlan) -> Optional[str]:
    """Clave del rol cuya tabla es `vlan` (la VLAN de una sesión es la tabla de su rol), o None."""
    for rol, d in politica.get("roles", {}).items():
        if int(d.get("tabla", -1)) == int(vlan):
            return rol
    return None


def roles_de_ascenso(politica: dict, rol_base: Optional[str]) -> List[str]:
    """Roles a los que se puede subir por el portal desde una sesión 802.1X con `rol_base` (`ascenso` en policy.yaml)."""
    return list((politica.get("ascenso") or {}).get(rol_base, []) or [])


def puede_ascender(politica: dict, rol_base: Optional[str], rol_destino: Optional[str]) -> bool:
    return bool(rol_base and rol_destino) and rol_destino in roles_de_ascenso(politica, rol_base)


def roles_login_directo(politica: dict) -> Optional[List[str]]:
    """Roles que pueden iniciar sesion en el portal desde un equipo SIN sesion (`portal.login_directo`); None = todos los de `portal.grupos`.
    Los demas solo entran subiendo un equipo ya autenticado por 802.1X (`ascenso`)."""
    d = (politica.get("portal") or {}).get("login_directo")
    return None if d is None else list(d)


def ascenso_exige_ubicacion(politica: dict) -> bool:
    return bool(politica.get("ascenso_exigir_ubicacion", True))


def tabla_cuarentena(politica: dict) -> Optional[int]:
    """Tabla (= VLAN) de cuarentena (`cuarentena.tabla` en policy.yaml); None si no hay sección `cuarentena`: sin cuarentena."""
    c = politica.get("cuarentena")
    return None if c is None else int((c or {}).get("tabla", TABLA_CUARENTENA))


def servicios_permitidos(politica: dict, rol_matriz: str) -> Dict[str, bool]:
    """{servicio: permitido} para un rol de la matriz; lo que no figura queda denegado."""
    res: Dict[str, bool] = {}
    for r in politica["rules"]:
        if r["src"] == rol_matriz:
            res[r["dst"]] = bool(r["allow"])
    return res


def _base(dpid: str, tabla: int, prioridad: int, criterios: list, instrucciones: list) -> dict:
    return {
        "priority": prioridad,
        "timeout": 0,
        "isPermanent": True,
        "deviceId": dpid,
        "tableId": tabla,
        "treatment": {"instructions": instrucciones},
        "selector": {"criteria": criterios},
    }


TABLA_PROACTIVA = 60   # fase E (docs/DISENO_FASE_E.md): adonde va el trafico IP permitido en modo "proactivo"


def _en_tabla_60(politica: dict, dpid: str) -> bool:
    r = politica.get("reenvio")
    if r in (None, "normal", ""):
        return False
    if r == "proactivo":
        return True
    lista = {x.strip() for x in str(r).split(",") if x.strip()}   # "core-1,core-2,borde": activacion por etapas
    return _NOMBRES_SWITCHES.get(dpid, dpid) in lista


def _salida(politica: dict, dpid: str) -> List[dict]:
    """Tras permitir una trama CON etiqueta: quitarla y, por defecto, NORMAL (switch L2 clasico, el riesgo de lazos
    vive aqui); con `reenvio: proactivo` (o este switch en la lista de `reenvio`) en policy.yaml, a la tabla 60,
    donde el vigilante ya instalo los flujos unicast del arbol de la topologia (nunca inunda)."""
    destino = {"type": "TABLE", "tableId": TABLA_PROACTIVA} if _en_tabla_60(politica, dpid) else {"type": "OUTPUT", "port": "NORMAL"}
    return [{"type": "L2MODIFICATION", "subtype": "VLAN_POP"}, destino]


def _normal(politica: dict, dpid: str) -> List[dict]:
    """Como `_salida` pero para trafico que ya llega SIN etiqueta (nada que quitar)."""
    return [{"type": "TABLE", "tableId": TABLA_PROACTIVA}] if _en_tabla_60(politica, dpid) else [{"type": "OUTPUT", "port": "NORMAL"}]


def flujos_tabla_rol(politica: dict, dpid: str, rol: str, tabla: int) -> List[dict]:
    """Flujos de la tabla de un rol de LDAP/RADIUS (por ejemplo 'docente')."""
    rol_matriz = politica["roles"][rol]["matriz"]
    permitidos = servicios_permitidos(politica, rol_matriz)
    # VLAN_VID es obligatorio: OVS rechaza pop_vlan (MATCH_INCONSISTENT) si el match no garantiza que el paquete lleva etiqueta.
    # La tabla de un rol coincide con su VLAN (el flujo de sesión hizo push_vlan con ese id).
    vlan = {"type": "VLAN_VID", "vlanId": tabla}
    flujos = [_base(dpid, tabla, PRIO_ROL, [vlan, {"type": "ETH_TYPE", "ethType": "0x0806"}], _salida(politica, dpid))]  # ARP
    for nombre, ok in sorted(permitidos.items()):
        srv = politica["services"].get(nombre)
        if not ok or not srv:
            continue
        flujos.append(_base(dpid, tabla, PRIO_ROL, [
            vlan,
            {"type": "ETH_TYPE", "ethType": "0x0800"},
            {"type": "IP_PROTO", "protocol": 6},
            {"type": "IPV4_DST", "ip": f"{srv['ip']}/32"},
            {"type": "TCP_DST", "tcpPort": int(srv["tcp"])},
        ], _salida(politica, dpid)))
    portal = politica.get("portal")
    if portal:   # con sesión también debe alcanzarse el portal (para ver el estado y cerrar sesión)
        flujos.append(_base(dpid, tabla, PRIO_ROL, [
            vlan, {"type": "ETH_TYPE", "ethType": "0x0800"}, {"type": "IP_PROTO", "protocol": 6},
            {"type": "IPV4_DST", "ip": f"{portal['ip']}/32"}, {"type": "TCP_DST", "tcpPort": int(portal["puerto"])}], _salida(politica, dpid)))
    flujos.append(_base(dpid, tabla, 0, [], []))   # sin instrucciones = DROP explícito
    return flujos




def flujos_confianza(politica: dict, dpid: str) -> List[dict]:
    """Un troncal/servidor no habla 802.1Q: hay que quitar la VLAN antes de NORMAL, igual que en las tablas de rol (_SALIDA),
    o el destino recibe la trama etiquetada y la descarta en silencio.

    A diferencia de una tabla de rol, aqui no hay un solo vlanId fijo (un core de confianza total ve trafico de TODOS los
    roles por el mismo puerto/troncal): el match tiene que aceptar cualquier VLAN. Pero en la practica llega de las dos
    formas, tenga o no etiqueta: el switch de acceso ya hizo VLAN_POP antes de su propio NORMAL (para que el host destino,
    si es local, reciba la trama sin 802.1Q), asi que lo que cruza el troncal hacia el core casi siempre llega SIN
    etiqueta. Por eso hacen falta dos reglas, no una:
      - con etiqueta (VlanId.ANY = 4096): hay que quitarla antes de NORMAL, o el destino la descarta en silencio.
      - sin etiqueta (VlanId.UNTAGGED = 65535): no hay nada que quitar; OVS rechaza el pop_vlan con MATCH_INCONSISTENT
        si el match no garantiza que el paquete lleve una etiqueta (confirmado en los logs de ONOS).
    Las dos van a la misma prioridad: los selectores son disjuntos (uno exige etiqueta, el otro exige que no la haya),
    asi que no hay ambiguedad de cual aplica.
    """
    CON_VLAN = {"type": "VLAN_VID", "vlanId": 4096}
    SIN_VLAN = {"type": "VLAN_VID", "vlanId": 65535}
    t = politica["trusted"].get(dpid)
    if not t:
        return []
    if t == "all":
        return [
            _base(dpid, 0, PRIO_CONFIANZA, [CON_VLAN], _salida(politica, dpid)),
            _base(dpid, 0, PRIO_CONFIANZA, [SIN_VLAN], _normal(politica, dpid)),
        ]
    flujos = []
    for p in t:
        flujos.append(_base(dpid, 0, PRIO_CONFIANZA, [CON_VLAN, {"type": "IN_PORT", "port": int(p)}], _salida(politica, dpid)))
        flujos.append(_base(dpid, 0, PRIO_CONFIANZA, [SIN_VLAN, {"type": "IN_PORT", "port": int(p)}], _normal(politica, dpid)))
    return flujos


def flujos_lldp(dpid: str) -> List[dict]:
    """LLDP/BDDP sobre la confianza (docs/DISENO_FASE_E.md §3.3, "capa de refuerzo").

    `flujos_confianza` casa por VLAN_VID, sin filtrar por ethertype, a prioridad 40001: en un puerto de confianza eso
    se traga el LLDP/BDDP antes de que llegue al catch-all genérico de R1 (prioridad 40000), y ONOS pierde el enlace
    aunque el cable siga arriba (confirmado en vivo: `GET /onos/v1/topology` con los 5 switches conectados pero
    `clusters` > 1). Con reenvío NORMAL no se nota (OVS conmuta localmente sin necesitar el enlace en ONOS), pero el
    vigilante en modo proactivo SÍ depende de que ONOS vea la topología real. Va en todos los switches, confíen o no:
    es inerte donde ya no había confianza de por medio."""
    return [
        _base(dpid, 0, PRIO_LLDP_REFUERZO, [{"type": "ETH_TYPE", "ethType": "0x88cc"}], [{"type": "OUTPUT", "port": "CONTROLLER"}]),
        _base(dpid, 0, PRIO_LLDP_REFUERZO, [{"type": "ETH_TYPE", "ethType": "0x8942"}], [{"type": "OUTPUT", "port": "CONTROLLER"}]),
    ]


def flujos_dhcp(dpid: str) -> List[dict]:
    """El DHCP del cliente (UDP 68 -> 67) va al controlador, donde lo atiende la app DHCP de ONOS (que responde por el mismo puerto).

    Va en la tabla 0 sobre el flujo de sesión: sin esta regla, un host con sesión mandaría su DHCP a la tabla de su rol, que lo descarta
    (ni ONOS lo vería: la regla propia de la app es de prioridad 40000, bajo la sesión). Sin sesión también llega, así que un host en
    cuarentena obtiene IP. No lleva VLAN: la app copia la VLAN de la petición en su respuesta y el host no habla 802.1Q."""
    return [_base(dpid, 0, PRIO_DHCP, [
        {"type": "ETH_TYPE", "ethType": "0x0800"}, {"type": "IP_PROTO", "protocol": 17},
        {"type": "UDP_SRC", "udpPort": 68}, {"type": "UDP_DST", "udpPort": 67}], [{"type": "OUTPUT", "port": "CONTROLLER"}])]


def flujos_cuarentena(politica: dict, dpid: str) -> List[dict]:
    """Cuarentena (vacía si policy.yaml no tiene `cuarentena`): lo que llega a la tabla 0 sin sesión ni otra regla recibe la VLAN de
    cuarentena y pasa a su tabla, que solo deja ARP y TCP al portal cautivo (el DHCP ya se atendió en la tabla 0). Es el estado de un
    invitado antes de iniciar sesión; al iniciarla, el flujo de sesión (40001) lo saca de aquí hacia la tabla de su rol."""
    tabla = tabla_cuarentena(politica)
    if tabla is None:
        return []
    # Con reenvío proactivo, la tabla de cuarentena (99) no puede usar
    # _salida(): esta manda al tráfico permitido a la tabla 60 y OpenFlow
    # solo permite goto_table hacia un número mayor. ARP y portal ya tienen
    # reglas de excepción en tabla 0 que llevan al árbol (tabla 60). Por ello,
    # en modo proactivo la tabla 99 solo necesita el DROP por defecto.
    if _en_tabla_60(politica, dpid) and tabla >= TABLA_PROACTIVA:
        return [
            _base(dpid, 0, PRIO_CUARENTENA, [], [
                {"type": "L2MODIFICATION", "subtype": "VLAN_PUSH", "ethernetType": "0x8100"},
                {"type": "L2MODIFICATION", "subtype": "VLAN_ID", "vlanId": tabla},
                {"type": "TABLE", "tableId": tabla},
            ]),
            _base(dpid, tabla, 0, [], []),
        ]
    vlan = {"type": "VLAN_VID", "vlanId": tabla}
    flujos = [_base(dpid, 0, PRIO_CUARENTENA, [], [
        {"type": "L2MODIFICATION", "subtype": "VLAN_PUSH", "ethernetType": "0x8100"},
        {"type": "L2MODIFICATION", "subtype": "VLAN_ID", "vlanId": tabla},
        {"type": "TABLE", "tableId": tabla}]),
        _base(dpid, tabla, PRIO_ROL, [vlan, {"type": "ETH_TYPE", "ethType": "0x0806"}], _salida(politica, dpid))]
    portal = politica.get("portal")
    if portal:
        flujos.append(_base(dpid, tabla, PRIO_ROL, [
            vlan, {"type": "ETH_TYPE", "ethType": "0x0800"}, {"type": "IP_PROTO", "protocol": 6},
            {"type": "IPV4_DST", "ip": f"{portal['ip']}/32"}, {"type": "TCP_DST", "tcpPort": int(portal["puerto"])}], _salida(politica, dpid)))
    flujos.append(_base(dpid, tabla, 0, [], []))   # sin instrucciones = DROP explícito
    return flujos


def flujos_portal(politica: dict, dpid: str) -> List[dict]:
    """Flujos del portal cautivo en un switch de acceso (vacío si no figura en `portal.switches`).

    Un usuario sin sesión: (1) resuelve por ARP (al portal y a los destinos desviados); (2) puede abrir TCP hacia el portal; (3) si abre
    el destino original de un desvío, el paquete se reescribe hacia el portal (MAC, IP y puerto) y (4) la respuesta que llega por la
    troncal se reescribe de vuelta al destino original, de modo que el cliente cree haber hablado con él."""
    p = politica.get("portal")
    if not p or dpid not in p.get("switches", []):
        return []
    ip, mac, puerto = p["ip"], p["mac"], int(p["puerto"])
    tcp = [{"type": "ETH_TYPE", "ethType": "0x0800"}, {"type": "IP_PROTO", "protocol": 6}]
    normal = _normal(politica, dpid)
    flujos = []
    # El REST de ONOS 2.7 no sabe emparejar ARP_TPA: se permite el ARP en general (solo resuelve direcciones; no lleva datos).
    # NORMAL lo resuelve; CONTROLLER deja que ONOS aprenda al host (el portal necesita su ubicación).
    flujos.append(_base(dpid, 0, PRIO_PORTAL_ARP, [{"type": "ETH_TYPE", "ethType": "0x0806"}],
                        normal + [{"type": "OUTPUT", "port": "CONTROLLER"}]))
    for pt_ in [puerto] + [int(d["puerto_portal"]) for d in p.get("desvios", [])]:
        flujos.append(_base(dpid, 0, PRIO_PORTAL, tcp + [{"type": "IPV4_DST", "ip": f"{ip}/32"},
                                                         {"type": "TCP_DST", "tcpPort": pt_}], normal))
    troncales = politica.get("trusted", {}).get(dpid)
    for d in p.get("desvios", []):
        flujos.append(_base(dpid, 0, PRIO_PORTAL, tcp + [{"type": "IPV4_DST", "ip": f"{d['ip']}/32"},
                                                         {"type": "TCP_DST", "tcpPort": int(d["tcp"])}], [
            {"type": "L2MODIFICATION", "subtype": "ETH_DST", "mac": mac},
            {"type": "L3MODIFICATION", "subtype": "IPV4_DST", "ip": ip},
            {"type": "L4MODIFICATION", "subtype": "TCP_DST", "tcpPort": int(d["puerto_portal"])}] + normal))
        if isinstance(troncales, list):
            for t in troncales:                      # la respuesta vuelve por la troncal hacia los servidores
                flujos.append(_base(dpid, 0, PRIO_PORTAL_RETORNO, [{"type": "IN_PORT", "port": int(t)}] + tcp + [
                    {"type": "IPV4_SRC", "ip": f"{ip}/32"}, {"type": "TCP_SRC", "tcpPort": int(d["puerto_portal"])}], [
                    {"type": "L2MODIFICATION", "subtype": "ETH_SRC", "mac": d["mac"]},
                    {"type": "L3MODIFICATION", "subtype": "IPV4_SRC", "ip": d["ip"]},
                    {"type": "L4MODIFICATION", "subtype": "TCP_SRC", "tcpPort": int(d["tcp"])}] + normal))
    return flujos


def flujos_dispositivo(politica: dict, dpid: str) -> List[dict]:
    """Todo lo que R2 instala en un switch. Los de confianza total no llevan tablas de rol (no tienen usuarios)."""
    flujos = flujos_lldp(dpid) + flujos_confianza(politica, dpid) + flujos_portal(politica, dpid)
    if politica["trusted"].get(dpid) != "all":
        flujos += flujos_dhcp(dpid) + flujos_cuarentena(politica, dpid)
        for rol, datos in politica["roles"].items():
            flujos += flujos_tabla_rol(politica, dpid, rol, int(datos["tabla"]))
    return flujos


async def dispositivos(onos_url: str, auth: tuple) -> List[str]:
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{onos_url}/devices", auth=auth, timeout=3.0)
            return [d["id"] for d in r.json().get("devices", []) if d.get("available")]
        except (httpx.RequestError, ValueError):
            return []


async def sincronizar(politica: dict, dpids: List[str], onos_url: str, auth: tuple) -> Dict[str, int]:
    """Envía a ONOS los flujos de R2 de cada switch (idempotente: mismo selector y prioridad = mismo flujo)."""
    resultado: Dict[str, int] = {}
    async with httpx.AsyncClient() as client:
        for dpid in dpids:
            flujos = flujos_dispositivo(politica, dpid)
            if not flujos:
                continue
            try:
                r = await client.post(f"{onos_url}/flows", params={"appId": APP_ID},
                                      json={"flows": flujos}, auth=auth, timeout=5.0)
                resultado[dpid] = len(flujos) if r.status_code in (200, 201) else -r.status_code
                if r.status_code not in (200, 201):
                    print(f"  [R2 TABLAS ERROR] {dpid}: ONOS respondió {r.status_code}: {r.text[:200]}")
            except httpx.RequestError as e:
                print(f"  [R2 TABLAS ERROR] {dpid}: {e}")
    return resultado


async def purgar_sesiones_huerfanas(onos_url: str, auth: tuple, conservar_ids: Optional[set] = None) -> int:
    """Borra de ONOS los flujos de sesión que sobreviven a un reinicio del Policy Mapper o de la topología.

    Las sesiones viven en memoria del mapper pero sus flujos persisten en ONOS (y se reinstalan al reconectar un switch).
    Un flujo huérfano tiene prioridad sobre el EAPOL->controlador de R1: el supplicant del usuario nunca llega a
    autenticar y, peor, el tráfico seguiría pasando sin sesión. Tras un reinicio todos deben volver a autenticarse."""
    conservar_ids = {(str(d), str(fid)) for d, fid in (conservar_ids or set())}
    borrados = 0
    async with httpx.AsyncClient() as client:
        try:
            flujos = (await client.get(f"{onos_url}/flows", auth=auth, timeout=5.0)).json().get("flows", [])
        except (httpx.RequestError, ValueError):
            return 0
        for f in flujos:
            clave = (str(f.get("deviceId")), str(f.get("id")))
            if es_flujo_de_sesion(f) and clave not in conservar_ids:
                try:
                    r = await client.delete(f"{onos_url}/flows/{f['deviceId']}/{f['id']}", auth=auth, timeout=3.0)
                    borrados += 1 if r.status_code in (200, 204) else 0
                except httpx.RequestError:
                    pass
    return borrados


async def flujos_de_sesion_validos(sesiones: list, onos_url: str, auth: tuple) -> tuple:
    """Valida contra ONOS el flujo de cada sesión antes de rehidratar el estado persistido.

    Si ONOS no responde, lanza excepción: el arranque no debe borrar sesiones a ciegas.
    Devuelve (sesiones_validas, pares (DPID, flow_id) a conservar). Ante una inconsistencia
    falla antes de que el caller pueda purgar flujos.
    """
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{onos_url}/flows", auth=auth, timeout=8.0)
        response.raise_for_status()
        flows = response.json().get("flows", [])

    por_id = {(str(f.get("deviceId")), str(f.get("id"))): f for f in flows}
    validas = []
    conservar = set()
    for sesion in sesiones:
        f = por_id.get((sesion.dpid, str(sesion.flow_id)))
        if not f or f.get("state") not in ("ADDED", "PENDING_ADD") or int(f.get("tableId", -1)) != 0 or int(f.get("priority", -1)) != PRIO_SESION:
            raise RuntimeError(f"No se puede recuperar la sesión {sesion.mac}: su flujo no está presente/activo en ONOS")
        criterios = f.get("selector", {}).get("criteria", [])
        mac = next((str(c.get("mac", "")).lower() for c in criterios if c.get("type") == "ETH_SRC"), "")
        puerto = next((str(c.get("port", "")) for c in criterios if c.get("type") == "IN_PORT"), "")
        if mac != sesion.mac.lower() or puerto != str(sesion.port):
            raise RuntimeError(f"No se puede recuperar la sesión {sesion.mac}: MAC o puerto del flujo no coincide")
        instrucciones = f.get("treatment", {}).get("instructions", [])
        vlan = next((int(i["vlanId"]) for i in instrucciones if i.get("subtype") == "VLAN_ID" and i.get("vlanId") is not None), None)
        destino = next((int(i["tableId"]) for i in instrucciones if i.get("type") == "TABLE" and i.get("tableId") is not None), None)
        tiene_push = any(i.get("subtype") == "VLAN_PUSH" for i in instrucciones)
        if not tiene_push or vlan != int(sesion.vlan) or destino != int(sesion.vlan):
            raise RuntimeError(f"No se puede recuperar la sesión {sesion.mac}: VLAN del flujo no coincide")
        validas.append(sesion)
        conservar.add((sesion.dpid, str(sesion.flow_id)))
    observados = {
        (str(f.get("deviceId")), str(f.get("id")))
        for f in flows if es_flujo_de_sesion(f)
    }
    if observados != conservar:
        raise RuntimeError("El inventario de flujos 40001 no coincide con el respaldo; arranque cancelado sin borrar flujos")
    return validas, conservar


def dispositivos_incompletos(politica: dict, dpids: List[str], flujos_onos: List[dict]) -> List[str]:
    """Switches a los que les faltan flujos de R2 (pura: recibe los flujos que ONOS tiene bajo el appId de R2).

    Reenviar siempre todo ponía los flujos en PENDING_ADD y reiniciaba sus contadores en cada admisión y cada 15 s.
    Se exige que cada flujo esperado exista en estado ADDED y con el mismo tratamiento: un flujo viejo o pendiente
    con el mismo selector no hace que el switch parezca completo."""
    def canonizar_selector(selector: dict) -> str:
        criterios = []
        for criterio in selector.get("criteria", []):
            c = dict(criterio)
            if c.get("type") == "ETH_TYPE" and c.get("ethType"):
                c["ethType"] = hex(int(str(c["ethType"]), 16))
            criterios.append(c)
        criterios.sort(key=lambda c: json.dumps(c, sort_keys=True, separators=(",", ":")))
        return json.dumps(criterios, sort_keys=True, separators=(",", ":"))

    def canonizar_tratamiento(tratamiento: dict) -> str:
        t = dict(tratamiento)
        t["instructions"] = [dict(i) for i in t.get("instructions", [])]
        # ONOS añade `deferred: []` al serializar reglas aunque el cliente no
        # lo envíe; no cambia el tratamiento del paquete.
        t.pop("deferred", None)
        for instruccion in t.get("instructions", []):
            if instruccion.get("type") == "TABLE" and "tableId" in instruccion:
                instruccion["tableId"] = str(instruccion["tableId"])
        return json.dumps(t, sort_keys=True, separators=(",", ":"))

    def firma(f: dict) -> tuple:
        return (
            f.get("deviceId"), int(f.get("tableId", -1)), int(f.get("priority", -1)),
            canonizar_selector(f.get("selector", {})),
            canonizar_tratamiento(f.get("treatment", {})),
        )

    presentes = {firma(f) for f in flujos_onos if f.get("state") == "ADDED"}
    return [d for d in dpids if any(
        firma(esperado) not in presentes for esperado in flujos_dispositivo(politica, d)
    )]


async def faltantes(politica: dict, dpids: List[str], onos_url: str, auth: tuple) -> List[str]:
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{onos_url}/flows/application/{APP_ID}", auth=auth, timeout=3.0)
            flujos = r.json().get("flows", []) if r.status_code == 200 else []   # 404: el appId aún no existe
        except (httpx.RequestError, ValueError):
            return list(dpids)                                                  # sin información: se reenvía por seguridad
    return dispositivos_incompletos(politica, dpids, flujos)
