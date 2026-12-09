"""Pruebas de policy_tables.py (sin red ni ONOS). Ejecutar desde overlays/r2-policy:  python -m pytest tests -q"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import policy_tables as pt  # noqa: E402

S1, S2 = "of:0000000000000001", "of:0000000000000002"


@pytest.fixture(scope="module")
def pol():
    return pt.cargar_politica()


def destinos(flujos):
    """{(ip, puerto)} de los flujos que permiten un servicio (sin contar el portal, que todos los roles alcanzan)."""
    res = set()
    for f in flujos:
        c = {x["type"]: x for x in f["selector"]["criteria"]}
        if "IPV4_DST" in c and c["IPV4_DST"]["ip"] != "10.0.0.60/32":
            res.add((c["IPV4_DST"]["ip"].split("/")[0], c["TCP_DST"]["tcpPort"]))
    return res


def test_docente_alcanza_sus_servicios_y_no_los_denegados(pol):
    d = destinos(pt.flujos_tabla_rol(pol, S1, "docente", 10))
    assert ("10.0.0.50", 8101) in d          # grade_system: permitido al profesor
    assert ("10.0.0.40", 8001) in d          # virtual_library
    assert ("10.0.0.50", 8102) not in d      # student_records: denegado al profesor
    assert ("10.0.0.50", 8105) not in d      # network_management: solo administrador


def test_alumno_solo_alcanza_servicios_academicos_abiertos(pol):
    d = destinos(pt.flujos_tabla_rol(pol, S1, "alumno", 20))
    assert d == {("10.0.0.40", 8001), ("10.0.0.40", 8002), ("10.0.0.40", 8003)}
    assert ("10.0.0.50", 8101) not in d      # grade_system: denegado al alumno


def test_cada_tabla_tiene_arp_y_drop_por_defecto(pol):
    f = pt.flujos_tabla_rol(pol, S1, "alumno", 20)
    assert all(x["tableId"] == 20 and x["deviceId"] == S1 for x in f)
    assert any(c["ethType"] == "0x0806" for x in f for c in x["selector"]["criteria"] if c["type"] == "ETH_TYPE")
    drop = [x for x in f if x["priority"] == 0]
    assert len(drop) == 1 and drop[0]["treatment"]["instructions"] == []


def test_los_permitidos_quitan_la_vlan_y_salen_por_normal(pol):
    for x in pt.flujos_tabla_rol(pol, S1, "docente", 10):
        if x["priority"] == pt.PRIO_ROL:
            assert x["treatment"]["instructions"] == [
                {"type": "L2MODIFICATION", "subtype": "VLAN_POP"}, {"type": "OUTPUT", "port": "NORMAL"}]


def test_servicio_sin_catalogo_no_genera_flujo(pol):
    # internet esta permitido al docente en la matriz pero no tiene host en el catalogo
    assert "internet" not in pol["services"]
    n = len(pt.flujos_tabla_rol(pol, S1, "docente", 10))
    permitidos = [s for s, ok in pt.servicios_permitidos(pol, "professor").items() if ok and s in pol["services"]]
    assert n == len(permitidos) + 3          # + ARP + portal + DROP


def test_switch_de_confianza_total_no_lleva_tablas_de_rol(pol):
    f = [x for x in pt.flujos_dispositivo(pol, S2) if x["priority"] != pt.PRIO_LLDP_REFUERZO]
    assert len(f) == 2 and f[0]["tableId"] == 0 and f[1]["tableId"] == 0
    assert f[0]["selector"]["criteria"] == [{"type": "VLAN_VID", "vlanId": 4096}]
    assert f[1]["selector"]["criteria"] == [{"type": "VLAN_VID", "vlanId": 65535}]
    assert {"type": "L2MODIFICATION", "subtype": "VLAN_POP"} in f[0]["treatment"]["instructions"]
    assert f[1]["treatment"]["instructions"] == [{"type": "OUTPUT", "port": "NORMAL"}]  # sin etiqueta, nada que quitar
    assert f[0]["priority"] == pt.PRIO_CONFIANZA


def test_la_confianza_quita_la_vlan_antes_de_normal(pol):
    # un troncal o un servidor no habla 802.1Q: sin VLAN_POP, NORMAL entrega la trama etiquetada y el destino la descarta
    f = pt.flujos_confianza(pol, S2)[0]
    assert f["treatment"]["instructions"] == pt._salida(pol, S2)
    assert {"type": "L2MODIFICATION", "subtype": "VLAN_POP"} in f["treatment"]["instructions"]
    # y el match tiene que exigir "etiquetado, cualquier VLAN" (VlanId.ANY = 4096): sin esto OVS rechaza el
    # pop_vlan con MATCH_INCONSISTENT porque no hay garantia de que el paquete lleve una etiqueta que quitar
    assert {"type": "VLAN_VID", "vlanId": 4096} in f["selector"]["criteria"]


def test_switch_de_acceso_lleva_puerto_de_confianza_y_las_tablas_de_rol(pol):
    f = pt.flujos_dispositivo(pol, S1)
    confianza = pt.flujos_confianza(pol, S1)
    assert len(confianza) == 2
    assert confianza[0]["selector"]["criteria"] == [{"type": "VLAN_VID", "vlanId": 4096}, {"type": "IN_PORT", "port": 4}]
    assert confianza[1]["selector"]["criteria"] == [{"type": "VLAN_VID", "vlanId": 65535}, {"type": "IN_PORT", "port": 4}]
    assert {x["tableId"] for x in f} == {0, 10, 20, 40, 45, 50, 99}      # 99 = cuarentena


def test_switch_desconocido_no_recibe_nada(pol):
    assert pt.flujos_confianza(pol, "of:00000000000000ff") == []
    assert pt.servicios_permitidos(pol, "rol-inexistente") == {}


def test_la_prioridad_de_rol_no_pisa_la_banda_de_r1_r5():
    assert pt.PRIO_ROL < 40000 and pt.PRIO_CONFIANZA == 40001


def test_los_flujos_con_pop_vlan_exigen_el_vlan_vid_de_su_rol(pol):
    # sin VLAN_VID, OVS responde MATCH_INCONSISTENT al pop_vlan (visto en el laboratorio)
    for rol, tabla in (("docente", 10), ("alumno", 20), ("soporte", 40), ("superadmin", 45), ("invitado", 50)):
        for x in pt.flujos_tabla_rol(pol, S1, rol, tabla):
            if x["priority"] == pt.PRIO_ROL:
                assert {"type": "VLAN_VID", "vlanId": tabla} in x["selector"]["criteria"]

def test_administrador_alcanza_todos_los_servicios_del_catalogo_menos_el_panel(pol):
    # admin_panel es SOLO del superadmin (su propia matriz): soporte (matriz administrator) ya no lo alcanza.
    d = destinos(pt.flujos_tabla_rol(pol, S1, "soporte", 40))
    esperado = {(s["ip"], int(s["tcp"])) for nombre, s in pol["services"].items() if nombre != "admin_panel"}
    assert d == esperado
    assert len(pt.flujos_tabla_rol(pol, S1, "soporte", 40)) == len(esperado) + 3   # + ARP + portal + DROP


def test_solo_los_flujos_de_sesion_se_consideran_huerfanos():
    sesion = {"priority": 40001, "tableId": 0, "selector": {"criteria": [{"type": "IN_PORT", "port": 1}, {"type": "ETH_SRC", "mac": "00:00:00:00:00:11"}]}}
    confianza = {"priority": 40001, "tableId": 0, "selector": {"criteria": [{"type": "IN_PORT", "port": 4}]}}
    rol = {"priority": 30000, "tableId": 10, "selector": {"criteria": [{"type": "ETH_SRC", "mac": "00:00:00:00:00:11"}]}}
    assert pt.es_flujo_de_sesion(sesion)
    assert not pt.es_flujo_de_sesion(confianza) and not pt.es_flujo_de_sesion(rol)


# ---------- solo se reenvía lo que falta (evita PENDING_ADD y el reinicio de contadores) ----------
def _flujos_onos(pol, dpid, estado="ADDED", quitar=0):
    f = [{**flujo, "state": estado} for flujo in pt.flujos_dispositivo(pol, dpid)]
    return f[quitar:]


def test_no_reenvia_si_ya_estan_todos_los_flujos(pol):
    onos = _flujos_onos(pol, S1) + _flujos_onos(pol, S2)
    assert pt.dispositivos_incompletos(pol, [S1, S2], onos) == []


def test_reenvia_solo_al_switch_al_que_le_faltan(pol):
    onos = _flujos_onos(pol, S1, quitar=1) + _flujos_onos(pol, S2)
    assert pt.dispositivos_incompletos(pol, [S1, S2], onos) == [S1]


def test_los_flujos_pendientes_no_cuentan_como_instalados(pol):
    assert pt.dispositivos_incompletos(pol, [S1], _flujos_onos(pol, S1, estado="PENDING_ADD")) == [S1]


def test_un_flujo_agregado_con_tratamiento_viejo_no_cuenta_como_instalado(pol):
    onos = _flujos_onos(pol, S1)
    onos[0]["treatment"] = {"instructions": [{"type": "NOACTION"}]}
    assert pt.dispositivos_incompletos(pol, [S1], onos) == [S1]


def test_un_switch_nuevo_sin_flujos_se_detecta(pol):
    assert pt.dispositivos_incompletos(pol, [S1, S2], []) == [S1, S2]

# ---------- portal cautivo ----------
def test_el_invitado_solo_alcanza_el_portal_universitario(pol):
    d = destinos(pt.flujos_tabla_rol(pol, S1, "invitado", 50))
    assert d == {("10.0.0.40", 8003)}


def test_el_portal_solo_se_instala_en_los_switches_de_acceso(pol, monkeypatch):
    # S1/S2 son DPID de prueba, no los reales de policy.yaml (acc-1/acc-2): depender de que coincidan por
    # casualidad es justo el bug que se encontro el 8-dic (portal.switches con un DPID que no existe en la VNRT).
    monkeypatch.setitem(pol["portal"], "switches", [S1])
    assert pt.flujos_portal(pol, S1) and pt.flujos_portal(pol, S2) == []


def test_un_usuario_sin_sesion_puede_resolver_y_llegar_al_portal(pol, monkeypatch):
    monkeypatch.setitem(pol["portal"], "switches", [S1])   # S1 es DPID de prueba, no el real de policy.yaml
    f = pt.flujos_portal(pol, S1)
    arp = [x for x in f if x["priority"] == pt.PRIO_PORTAL_ARP and not any(c["type"] == "IP_PROTO" for c in x["selector"]["criteria"])]
    assert len(arp) == 1 and arp[0]["selector"]["criteria"] == [{"type": "ETH_TYPE", "ethType": "0x0806"}]
    assert {"type": "OUTPUT", "port": "CONTROLLER"} in arp[0]["treatment"]["instructions"]
    tcp = {c["tcpPort"] for x in f if x["priority"] == pt.PRIO_PORTAL for c in x["selector"]["criteria"]
           if c["type"] == "TCP_DST" and {"type": "IPV4_DST", "ip": "10.0.0.60/32"} in x["selector"]["criteria"]}
    assert tcp == {8080, 8083}


def test_el_desvio_reescribe_hacia_el_portal(pol, monkeypatch):
    monkeypatch.setitem(pol["portal"], "switches", [S1])   # S1 es DPID de prueba, no el real de policy.yaml
    desvio = [x for x in pt.flujos_portal(pol, S1)
              if {"type": "IPV4_DST", "ip": "10.0.0.40/32"} in x["selector"]["criteria"] and x["priority"] == pt.PRIO_PORTAL][0]
    assert {"type": "TCP_DST", "tcpPort": 8003} in desvio["selector"]["criteria"]
    ins = desvio["treatment"]["instructions"]
    assert {"type": "L2MODIFICATION", "subtype": "ETH_DST", "mac": "02:00:00:00:00:60"} in ins
    assert {"type": "L3MODIFICATION", "subtype": "IPV4_DST", "ip": "10.0.0.60"} in ins
    assert {"type": "L4MODIFICATION", "subtype": "TCP_DST", "tcpPort": 8083} in ins and ins[-1] == {"type": "OUTPUT", "port": "NORMAL"}


def test_la_respuesta_se_reescribe_de_vuelta_por_la_troncal_y_gana_a_la_confianza(pol, monkeypatch):
    monkeypatch.setitem(pol["portal"], "switches", [S1])   # S1 es DPID de prueba, no el real de policy.yaml
    retorno = [x for x in pt.flujos_portal(pol, S1) if x["priority"] == pt.PRIO_PORTAL_RETORNO and x["tableId"] == 0
               and any(c["type"] == "IP_PROTO" for c in x["selector"]["criteria"])]
    assert len(retorno) == 1 and {"type": "IN_PORT", "port": 4} in retorno[0]["selector"]["criteria"]
    ins = retorno[0]["treatment"]["instructions"]
    assert {"type": "L3MODIFICATION", "subtype": "IPV4_SRC", "ip": "10.0.0.40"} in ins
    assert {"type": "L4MODIFICATION", "subtype": "TCP_SRC", "tcpPort": 8003} in ins
    assert pt.PRIO_PORTAL_RETORNO > pt.PRIO_CONFIANZA


def test_el_desvio_queda_bajo_la_sesion_de_r2(pol):
    assert pt.PRIO_PORTAL < pt.PRIO_SESION          # con sesión, nunca se desvía


def test_con_sesion_todos_los_roles_alcanzan_el_portal_para_cerrar_sesion(pol):
    for rol, tabla in (("docente", 10), ("alumno", 20), ("soporte", 40), ("superadmin", 45), ("invitado", 50)):
        cs = [{x["type"]: x for x in f["selector"]["criteria"]} for f in pt.flujos_tabla_rol(pol, S1, rol, tabla)]
        assert any(c.get("IPV4_DST", {}).get("ip") == "10.0.0.60/32" and c["TCP_DST"]["tcpPort"] == 8080 for c in cs if "TCP_DST" in c)


def test_duracion_de_la_sesion_del_portal_por_rol(pol):
    assert pt.duracion_sesion_portal(pol, "invitado") == 1800
    assert pt.duracion_sesion_portal(pol, "docente") == 28800          # cae en `default`
    assert pt.duracion_sesion_portal({}, "invitado") == 28800          # sin configuración


def test_solo_vencen_las_sesiones_con_plazo_cumplido():
    from session_manager import ActiveSession, SessionManager
    m = SessionManager()
    m.register_session(ActiveSession("a", "00:00:00:00:00:01", "d", "1", 50, "Invitado", expira=100.0, metodo="Portal"))
    m.register_session(ActiveSession("b", "00:00:00:00:00:02", "d", "2", 20, "Alumno"))                 # 802.1X: no vence
    m.register_session(ActiveSession("c", "00:00:00:00:00:03", "d", "3", 50, "Invitado", expira=900.0, metodo="Portal"))
    assert [s.username for s in m.vencidas(500.0)] == ["a"]


# --- policy.local.yaml: lo propio de un despliegue (puertos de confianza y portal de un slice) se mezcla con policy.yaml

def test_la_politica_local_se_mezcla_con_la_del_repositorio(tmp_path):
    base = tmp_path / "policy.yaml"
    base.write_text('roles: {docente: {matriz: professor, tabla: 10}}\n'
                    'trusted: {"of:0000000000000001": [4], "of:0000000000000002": all}\n'
                    'portal: {ip: 10.0.0.60, puerto: 8080, switches: ["of:0000000000000001"], desvios: [{ip: 10.0.0.40}]}\n')
    (tmp_path / "policy.local.yaml").write_text('trusted: {"of:00001a749039894a": [1, 3]}\n'
                                                'portal: {switches: ["of:00001a749039894a"], desvios: []}\n')
    p = pt.cargar_politica(str(base))
    assert p["trusted"]["of:00001a749039894a"] == [1, 3]                 # se suma el switch del slice
    assert p["trusted"]["of:0000000000000001"] == [4]                    # y lo del repositorio se conserva
    assert p["portal"]["switches"] == ["of:00001a749039894a"] and p["portal"]["desvios"] == []
    assert p["portal"]["ip"] == "10.0.0.60"                              # lo que el archivo local no menciona no se toca


def test_sin_politica_local_no_cambia_nada(tmp_path):
    base = tmp_path / "policy.yaml"
    base.write_text('trusted: {"of:0000000000000001": [4]}\n')
    assert pt.cargar_politica(str(base))["trusted"] == {"of:0000000000000001": [4]}


# --- DHCP y cuarentena

def _por_tabla(flujos, tabla):
    return [f for f in flujos if f["tableId"] == tabla]


def test_el_dhcp_del_cliente_va_al_controlador_sobre_la_sesion(pol):
    [f] = pt.flujos_dhcp(S1)
    crit = {c["type"]: c for c in f["selector"]["criteria"]}
    assert f["tableId"] == 0 and f["priority"] == pt.PRIO_DHCP > pt.PRIO_SESION
    assert crit["IP_PROTO"]["protocol"] == 17 and crit["UDP_SRC"]["udpPort"] == 68 and crit["UDP_DST"]["udpPort"] == 67
    assert f["treatment"]["instructions"] == [{"type": "OUTPUT", "port": "CONTROLLER"}]       # sin VLAN: la app copia la de la peticion


def test_un_switch_de_acceso_lleva_el_dhcp_y_la_cuarentena_pero_el_core_no(pol):
    acceso = pt.flujos_dispositivo(pol, "of:00000000000000aa")
    assert any(f["priority"] == pt.PRIO_DHCP for f in acceso) and any(f["priority"] == pt.PRIO_CUARENTENA for f in acceso)
    assert pt.flujos_dispositivo(pol, S2) == pt.flujos_lldp(S2) + pt.flujos_confianza(pol, S2)   # confianza total (Core): ni tablas ni DHCP ni cuarentena


def test_lo_que_no_tiene_sesion_va_a_la_cuarentena_y_solo_alcanza_arp_y_el_portal(pol):
    t = pt.tabla_cuarentena(pol)
    assert t == 99 and t not in {d["tabla"] for d in pol["roles"].values()}
    f = pt.flujos_cuarentena(pol, S1)
    entrada = [x for x in f if x["tableId"] == 0]
    assert len(entrada) == 1 and entrada[0]["priority"] == pt.PRIO_CUARENTENA and entrada[0]["selector"]["criteria"] == []
    assert [i.get("vlanId") or i.get("tableId") for i in entrada[0]["treatment"]["instructions"] if i["type"] != "L2MODIFICATION" or i["subtype"] == "VLAN_ID"] == [t, t]
    en_tabla = _por_tabla(f, t)
    assert destinos(en_tabla) == set()                                          # ningun servicio de los roles
    portal = [x for x in en_tabla if any(c["type"] == "IPV4_DST" and c["ip"] == "10.0.0.60/32" for c in x["selector"]["criteria"])]
    assert len(portal) == 1 and any(c["type"] == "TCP_DST" and c["tcpPort"] == 8080 for c in portal[0]["selector"]["criteria"])
    assert any(c["type"] == "ETH_TYPE" and c["ethType"] == "0x0806" for x in en_tabla for c in x["selector"]["criteria"])    # ARP
    assert [x for x in en_tabla if x["priority"] == 0][0]["treatment"]["instructions"] == []                             # y el resto, DROP


def test_cada_flujo_de_la_cuarentena_que_saca_la_vlan_la_tiene_en_el_match(pol):
    # OVS rechaza pop_vlan si el match no garantiza que el paquete lleva etiqueta
    for x in _por_tabla(pt.flujos_cuarentena(pol, S1), 99):
        if any(i.get("subtype") == "VLAN_POP" for i in x["treatment"]["instructions"]):
            assert {"type": "VLAN_VID", "vlanId": 99} in x["selector"]["criteria"]


def test_sin_la_seccion_cuarentena_no_hay_cuarentena(pol):
    sin = {k: v for k, v in pol.items() if k != "cuarentena"}
    assert pt.tabla_cuarentena(sin) is None and pt.flujos_cuarentena(sin, S1) == []
    assert not any(f["priority"] == pt.PRIO_CUARENTENA for f in pt.flujos_dispositivo(sin, S1))


def test_una_tabla_de_cuarentena_distinta_se_respeta(pol):
    otra = {**pol, "cuarentena": {"tabla": 77}}
    assert pt.tabla_cuarentena(otra) == 77 and {f["tableId"] for f in pt.flujos_cuarentena(otra, S1)} == {0, 77}


def test_cuarentena_proactiva_descarta_en_tabla_99_sin_goto_hacia_tabla_60(pol):
    proactiva = {**pol, "reenvio": "proactivo"}
    flujos = pt.flujos_cuarentena(proactiva, S1)
    cuarentena = [f for f in flujos if f["tableId"] == 99]
    assert len(cuarentena) == 1
    assert cuarentena[0]["priority"] == 0
    assert cuarentena[0]["treatment"]["instructions"] == []
    assert all(
        int(i["tableId"]) > int(f["tableId"])
        for f in flujos
        for i in f["treatment"]["instructions"]
        if i["type"] == "TABLE"
    )


def test_cuarentena_proactiva_respeta_lista_por_switch(pol, monkeypatch):
    # S1 es un DPID de prueba, no uno real de plan_arboles.NOMBRES: sin este monkeypatch nunca "esta en la lista"
    # (_en_tabla_60 lo busca por nombre corto), y la prueba terminaria comparando dos ramas distintas de la funcion.
    monkeypatch.setitem(pt._NOMBRES_SWITCHES, S1, "acc-1")
    dpid_no_enrutado = "of:00000000000000ff"
    dpid_acc1 = "of:0000e6925d87354b"  # DPID real del VNRT; las listas usan los nombres de plan_arboles.NOMBRES
    lista = {**pol, "reenvio": "core-1,core-2,borde,acc-1,acc-2"}
    normal = {**pol, "reenvio": "normal"}
    assert pt.flujos_cuarentena(lista, dpid_acc1) == [
        f for f in pt.flujos_cuarentena({**lista, "reenvio": "proactivo"}, dpid_acc1)
        if f["tableId"] == 0
    ] + [
        next(f for f in pt.flujos_cuarentena({**lista, "reenvio": "proactivo"}, dpid_acc1)
             if f["tableId"] == 99 and f["priority"] == 0)
    ]
    assert pt.flujos_cuarentena(lista, dpid_no_enrutado) == pt.flujos_cuarentena(normal, dpid_no_enrutado)


# ---- fase E: reenvio: proactivo (docs/DISENO_FASE_E.md) ----

def test_sin_la_bandera_reenvio_sigue_siendo_normal(pol):
    assert pt._salida(pol, S2) == [{"type": "L2MODIFICATION", "subtype": "VLAN_POP"}, {"type": "OUTPUT", "port": "NORMAL"}]
    assert pt._normal(pol, S2) == [{"type": "OUTPUT", "port": "NORMAL"}]


def test_reenvio_proactivo_cambia_normal_por_goto_tabla_60(pol):
    proactivo = {**pol, "reenvio": "proactivo"}
    assert pt._salida(proactivo, S2) == [{"type": "L2MODIFICATION", "subtype": "VLAN_POP"}, {"type": "TABLE", "tableId": 60}]
    assert pt._normal(proactivo, S2) == [{"type": "TABLE", "tableId": 60}]


def test_reenvio_por_lista_de_switches_activa_solo_esos(pol):
    # "core-1,core-2,borde": despliegue por etapas (nucleo/borde primero, sin usuarios; acceso despues)
    CORE1, ACC1 = "of:00007e3401ecd842", "of:0000e6925d87354b"
    por_etapas = {**pol, "reenvio": "core-1,core-2,borde"}
    assert pt._en_tabla_60(por_etapas, CORE1) is True
    assert pt._en_tabla_60(por_etapas, ACC1) is False
    assert pt._salida(por_etapas, CORE1)[-1] == {"type": "TABLE", "tableId": 60}
    assert pt._salida(por_etapas, ACC1)[-1] == {"type": "OUTPUT", "port": "NORMAL"}


def test_reenvio_proactivo_no_cambia_ninguna_politica_solo_la_entrega(pol):
    # mismas coincidencias y mismas prioridades; solo cambia el "a donde" (invariante #2 de DISENO_FASE_E.md)
    proactivo = {**pol, "reenvio": "proactivo"}
    for rol, tabla in (("docente", 10), ("alumno", 20), ("soporte", 40), ("superadmin", 45), ("invitado", 50)):
        normales = pt.flujos_tabla_rol(pol, S1, rol, tabla)
        proactivos = pt.flujos_tabla_rol(proactivo, S1, rol, tabla)
        assert len(normales) == len(proactivos)
        for a, b in zip(normales, proactivos):
            assert a["priority"] == b["priority"] and a["selector"] == b["selector"]
            assert a["treatment"]["instructions"] == b["treatment"]["instructions"] or {"type": "OUTPUT", "port": "NORMAL"} in a["treatment"]["instructions"]


def test_reenvio_proactivo_nunca_inunda(pol):
    # invariante #1 de DISENO_FASE_E.md: ningun flujo generado en modo proactivo trae NORMAL/FLOOD/ALL
    proactivo = {**pol, "reenvio": "proactivo"}
    for dpid in (S1, S2):
        for f in pt.flujos_dispositivo(proactivo, dpid):
            for i in f["treatment"]["instructions"]:
                if i.get("type") == "OUTPUT":
                    assert i["port"] not in ("NORMAL", "FLOOD", "ALL")


def test_lldp_y_bddp_van_al_controlador_sobre_la_confianza(pol):
    f = pt.flujos_lldp(S2)
    assert len(f) == 2
    for x in f:
        assert x["priority"] == pt.PRIO_LLDP_REFUERZO > pt.PRIO_CONFIANZA
        assert x["treatment"]["instructions"] == [{"type": "OUTPUT", "port": "CONTROLLER"}]
    assert {x["selector"]["criteria"][0]["ethType"] for x in f} == {"0x88cc", "0x8942"}


def test_todo_switch_lleva_lldp_aunque_no_tenga_confianza(pol):
    assert {f["priority"] for f in pt.flujos_dispositivo(pol, S1)} >= {pt.PRIO_LLDP_REFUERZO}


def test_reenvio_proactivo_tambien_cubre_confianza_y_portal(pol):
    proactivo = {**pol, "reenvio": "proactivo"}
    for f in pt.flujos_confianza(proactivo, S2):
        assert {"type": "TABLE", "tableId": 60} in f["treatment"]["instructions"]
    for f in pt.flujos_portal(proactivo, S1):
        if f["priority"] in (pt.PRIO_PORTAL, pt.PRIO_PORTAL_ARP, pt.PRIO_PORTAL_RETORNO):
            assert any(i == {"type": "TABLE", "tableId": 60} for i in f["treatment"]["instructions"])


# ------------------------------------------------------------------ excepciones.yaml (portado de topologia14-deploy, ver excepciones.py)

def test_sin_excepciones_yaml_no_hay_excepciones(pol):
    assert "excepciones" not in pol         # policy.yaml de este repo no tiene excepciones.yaml junto a si


def test_cargar_politica_fusiona_excepciones_yaml(tmp_path):
    base = tmp_path / "policy.yaml"
    base.write_text(
        'roles: {docente: {matriz: professor, tabla: 10}}\n'
        'services: {grade_system: {ip: 10.0.0.50, tcp: 8101}}\n'
        'rules: [{src: professor, dst: grade_system, allow: false}]\n'
    )
    (tmp_path / "excepciones.yaml").write_text(
        'roles: [docente]\n'
        'no_excepcionables: []\n'
        'lista:\n'
        '  - {usuario: profesor02, servicios: [grade_system], motivo: "Coordinacion"}\n'
    )
    p = pt.cargar_politica(str(base))
    assert p["excepciones"]["roles"] == ["docente"]
    assert p["excepciones"]["lista"] == [{"usuario": "profesor02", "servicios": ["grade_system"], "hasta": None, "motivo": "Coordinacion"}]


def test_cargar_politica_rechaza_un_excepciones_yaml_invalido(tmp_path):
    base = tmp_path / "policy.yaml"
    base.write_text('roles: {docente: {matriz: professor, tabla: 10}}\nservices: {}\nrules: []\n')
    (tmp_path / "excepciones.yaml").write_text('roles: [rol_que_no_existe]\n')
    with pytest.raises(pt.excepciones.ExcepcionesInvalidas):
        pt.cargar_politica(str(base))


# ------------------------------------------------------------------ rol superadmin (matriz propia, panel; ver policy.yaml)

def test_el_superadmin_tiene_su_propia_tabla_y_su_propia_matriz(pol):
    info = pol["roles"]["superadmin"]
    assert info == {"matriz": "superadmin", "tabla": 45}
    assert info["matriz"] not in {d["matriz"] for r, d in pol["roles"].items() if r != "superadmin"}


def test_solo_el_superadmin_llega_al_panel(pol):
    assert pol["services"]["admin_panel"]["tcp"] == 8480
    for rol, datos in pol["roles"].items():
        permitido = pt.servicios_permitidos(pol, datos["matriz"]).get("admin_panel", False)
        assert permitido == (rol == "superadmin"), rol


def test_el_superadmin_conserva_todo_lo_del_administrador(pol):
    admin = {s for s, ok in pt.servicios_permitidos(pol, "administrator").items() if ok}
    super_ = {s for s, ok in pt.servicios_permitidos(pol, "superadmin").items() if ok}
    assert admin and admin <= super_ and super_ - admin == {"admin_panel"}


def test_el_administrador_de_soporte_no_hereda_el_panel(pol):
    assert not pt.servicios_permitidos(pol, "administrator").get("admin_panel")


def test_la_tabla_45_tiene_el_panel_y_la_40_no(pol):
    def puertos(rol, tabla):
        return {c["tcpPort"] for f in pt.flujos_tabla_rol(pol, S1, rol, tabla) if f["priority"] == pt.PRIO_ROL
                for c in f["selector"]["criteria"] if c["type"] == "TCP_DST"}
    assert 8480 in puertos("superadmin", 45) and 8480 not in puertos("soporte", 40)


def test_el_switch_de_acceso_instala_la_tabla_45_con_los_demas_roles(pol):
    tablas = {f["tableId"] for f in pt.flujos_dispositivo(pol, S1)}
    assert {10, 20, 40, 45, 50, 99} <= tablas


def test_el_superadmin_no_entra_directo_por_el_portal(pol):
    assert "superadmin" not in (pol.get("portal") or {}).get("grupos", {})
    directos = pt.roles_login_directo(pol)
    assert directos is None or "superadmin" not in directos


def test_el_panel_tiene_su_propia_tabla_de_grupos_separada_del_portal(pol):
    """El superadmin no esta en `portal.grupos` (no usa el portal), pero debe poder resolver a rol via `panel.grupos`:
    sin esta tabla propia, portal_auth.rol_de_panel nunca devolveria "superadmin" y nadie entraria al panel."""
    import portal_auth as pa
    assert pol["panel"]["grupos"] == {"superadmin": "superadmin"}
    assert pa.rol_de_panel(pol, ["superadmin"]) == "superadmin"
    assert pa.rol_de_panel(pol, ["profesor"]) is None       # el grupo de portal no cuela en el panel
    assert pa.rol_de_grupos(pol, ["superadmin"]) is None     # ni al reves: el panel no cuela en el portal
