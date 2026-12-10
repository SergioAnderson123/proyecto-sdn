"""Roles creados desde el panel: la capa sobre la política, los cambios en LDAP (con el LDAP simulado de ldap3) y las rutas del mapper."""
import copy
import os
import sys

import pytest

pytest.importorskip("fastapi")
ldap3 = pytest.importorskip("ldap3")

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
import eventos  # noqa: E402
import ldap_admin  # noqa: E402
import policy_mapper as pm  # noqa: E402
import policy_tables  # noqa: E402
import portal_auth  # noqa: E402
import roles_propios  # noqa: E402
from session_manager import ActiveSession, session_store  # noqa: E402
from test_excepciones_y_panel import MAC, DPID, _login, _onos_con, _token_panel, _webhook, mundo  # noqa: E402,F401

BASE = portal_auth.LDAP_BASE
DN = f"uid={{}},ou=users,{BASE}".format


@pytest.fixture
def politica():
    return policy_tables.cargar_politica()


@pytest.fixture
def ldap(monkeypatch):
    """Un directorio simulado con un profesor, dos equipos alumno y el equipo superadmin."""
    con = ldap3.Connection(ldap3.Server("simulado"), user="cn=admin," + BASE, password="x", client_strategy=ldap3.MOCK_SYNC)
    con.strategy.add_entry("cn=admin," + BASE, {"userPassword": "x"})
    for uid, equipo in (("profesor01", False), ("alumno01", True), ("alumno02", True), ("superadmin01", True)):
        datos = {"objectClass": "inetOrgPerson", "uid": uid, "sn": uid, "cn": uid}
        if equipo:
            datos["physicalDeliveryOfficeName"] = "of:1"
        con.strategy.add_entry(DN(uid), datos)
    for cn, miembros in (("profesor", ["profesor01"]), ("alumno", ["alumno01", "alumno02"]), ("superadmin", ["superadmin01"])):
        con.strategy.add_entry(f"cn={cn},ou=groups,{BASE}", {"objectClass": "groupOfNames", "cn": cn, "member": [DN(m) for m in miembros]})
    con.bind()
    monkeypatch.setattr(ldap_admin, "conectar", lambda: con)
    return con


@pytest.fixture
def panel(mundo, ldap, monkeypatch, tmp_path):
    monkeypatch.setenv("ROLES_PATH", str(tmp_path / "roles.yaml"))
    monkeypatch.setattr(pm, "POLITICA", copy.deepcopy(pm.POLITICA))
    rehechas = []

    async def rehacer(tabla):
        rehechas.append(tabla)
    monkeypatch.setattr(pm, "_rehacer_tabla", rehacer)
    mundo["cab"] = {"Authorization": f"Bearer {_token_panel(mundo)}"}
    mundo["rehechas"] = rehechas
    return mundo


def _crear_rol(panel, nombre="laboratorio", servicios=("virtual_library", "print_server"), acceso=("ascenso", "certificado")):
    return panel["http"].post(f"/panel/roles/{nombre}", json={"servicios": list(servicios), "acceso": list(acceso)}, headers=panel["cab"])


# ------------------------------------------------------------------ la capa sobre la politica
def test_un_rol_propio_recibe_tabla_libre_y_solo_sus_servicios(politica):
    d = roles_propios.definir(politica, {}, "laboratorio", ["print_server"], ["certificado"])
    assert d["tabla"] not in (10, 20, 30, 40, 45, 50, 99) and d["tabla"] < 60
    roles_propios.aplicar(politica, {"laboratorio": d})
    assert policy_tables.servicios_permitidos(politica, "laboratorio") == {"print_server": True}
    assert "rol_laboratorio" not in politica["portal"]["grupos"]            # solo certificado: no entra por el portal
    flujos = policy_tables.flujos_tabla_rol(politica, DPID, "laboratorio", d["tabla"])
    assert any(c.get("tcpPort") == politica["services"]["print_server"]["tcp"] for f in flujos for c in f["selector"]["criteria"])


@pytest.mark.parametrize("nombre,servicios,acceso", [("docente", ["print_server"], ["ascenso"]), ("A B", ["print_server"], ["ascenso"]),
                                                     ("lab", ["admin_panel"], ["ascenso"]), ("lab", ["network_management"], ["ascenso"]),
                                                     ("lab", [], ["ascenso"]), ("lab", ["print_server"], [])])
def test_altas_no_validas(politica, nombre, servicios, acceso):
    with pytest.raises(roles_propios.RolInvalido):
        roles_propios.definir(politica, {}, nombre, servicios, acceso)


def test_el_acceso_elegido_decide_ascenso_y_login_directo(politica):
    roles_propios.aplicar(politica, {"visita": {"tabla": 11, "servicios": ["print_server"], "acceso": ["directo"]},
                                     "lab": {"tabla": 12, "servicios": ["print_server"], "acceso": ["ascenso"]}})
    assert "visita" in politica["portal"]["login_directo"] and "lab" not in politica["portal"]["login_directo"]
    assert "lab" in politica["ascenso"]["alumno"] and "visita" not in politica["ascenso"]["alumno"]
    assert pm.rol_de_802_1x(politica, "lab") is None                          # sin certificado no entra por 802.1X


# ------------------------------------------------------------------ rutas del mapper
def test_crear_rol_cuenta_y_entrar_por_el_portal(panel, ldap, monkeypatch):
    assert _crear_rol(panel).status_code == 200
    assert panel["rehechas"] == [pm.POLITICA["roles"]["laboratorio"]["tabla"]]
    r = panel["http"].post("/panel/cuentas", json={"usuario": "visitante1", "clave": "una-clave-larga", "rol": "laboratorio"}, headers=panel["cab"])
    assert r.status_code == 200, r.text
    datos = panel["http"].get("/panel/roles", headers=panel["cab"]).json()
    assert datos["cuentas"] == [{"usuario": "visitante1", "grupos": ["rol_laboratorio"]}]
    assert "laboratorio" in datos["roles_cuenta"] and "laboratorio" in datos["roles_equipo"]
    ldap.search(DN("visitante1"), "(objectClass=*)", attributes=["userPassword"])
    assert "una-clave-larga" not in str(ldap.entries[0]["userPassword"].value)      # se guarda con hash


def test_no_se_crean_cuentas_repetidas_ni_en_roles_sin_portal(panel):
    nueva = {"usuario": "profesor01", "clave": "una-clave-larga", "rol": "docente"}
    assert panel["http"].post("/panel/cuentas", json=nueva, headers=panel["cab"]).status_code == 400
    for rol in ("alumno", "superadmin", "soporte"):
        r = panel["http"].post("/panel/cuentas", json={"usuario": "otro1", "clave": "una-clave-larga", "rol": rol}, headers=panel["cab"])
        assert r.status_code == 400, rol
    corta = {"usuario": "otro1", "clave": "corta", "rol": "docente"}
    assert panel["http"].post("/panel/cuentas", json=corta, headers=panel["cab"]).status_code == 400


def test_solo_se_borran_las_cuentas_creadas_desde_el_panel(panel):
    assert panel["http"].delete("/panel/cuentas/profesor01", headers=panel["cab"]).status_code == 400
    assert panel["http"].delete("/panel/cuentas/alumno01", headers=panel["cab"]).status_code == 400
    panel["http"].post("/panel/cuentas", json={"usuario": "temporal1", "clave": "una-clave-larga", "rol": "docente"}, headers=panel["cab"])
    assert panel["http"].delete("/panel/cuentas/temporal1", headers=panel["cab"]).status_code == 200


def test_mover_un_equipo_a_un_rol_propio_cierra_su_sesion_y_lo_devuelve(panel, ldap):
    _crear_rol(panel)
    session_store.register_session(ActiveSession(username="alumno02@example.org", mac=MAC, dpid=DPID, port="2", vlan=20, rol="Alumno", flow_id="f1"))
    r = panel["http"].post("/panel/equipos/alumno02", json={"rol": "laboratorio"}, headers=panel["cab"])
    assert r.status_code == 200, r.text
    assert r.json()["sesiones_cerradas"] == 1 and session_store.get_by_mac(MAC) is None
    assert ldap_admin.miembros_de("rol_laboratorio") == ["alumno02"] and ldap_admin.miembros_de("alumno") == ["alumno01"]
    assert panel["http"].delete("/panel/roles/laboratorio", headers=panel["cab"]).status_code == 409   # tiene un equipo
    assert panel["http"].post("/panel/equipos/alumno02", json={"rol": "alumno"}, headers=panel["cab"]).status_code == 200
    assert panel["http"].delete("/panel/roles/laboratorio", headers=panel["cab"]).status_code == 200
    assert "laboratorio" not in pm.POLITICA["roles"]


def test_el_superadmin_no_cambia_de_rol(panel):
    _crear_rol(panel)
    assert panel["http"].post("/panel/equipos/superadmin01", json={"rol": "laboratorio"}, headers=panel["cab"]).status_code == 400
    assert panel["http"].post("/panel/equipos/profesor01", json={"rol": "laboratorio"}, headers=panel["cab"]).status_code == 400


def test_un_equipo_asignado_entra_por_802_1x_con_el_rol_propio(panel, monkeypatch):
    _crear_rol(panel)
    tabla = pm.POLITICA["roles"]["laboratorio"]["tabla"]
    monkeypatch.setattr(pm.portal_auth, "grupos_de", lambda u: ["rol_laboratorio"] if u == "alumno02" else [])
    _onos_con(monkeypatch, "alumno02@example.org")
    r = _webhook(panel, "alumno02@example.org", "")                # RADIUS no nombra ningún rol
    assert r.status_code == 200, r.text
    assert r.json()["Tunnel-Private-Group-Id"] == str(tabla) and session_store.get_by_mac(MAC).rol == "Laboratorio"


def test_la_admision_deja_en_events_que_servicios_puede_y_no_puede_alcanzar_el_rol(panel, monkeypatch):
    """R2: trazabilidad identidad -> servicios (no solo "admitido": qué puede y qué no puede alcanzar ese rol)."""
    _crear_rol(panel, servicios=("virtual_library", "print_server"))   # "laboratorio" en policy.yaml trae mas servicios por defecto
    monkeypatch.setattr(pm.portal_auth, "grupos_de", lambda u: ["rol_laboratorio"] if u == "alumno02" else [])
    _onos_con(monkeypatch, "alumno02@example.org")
    r = _webhook(panel, "alumno02@example.org", "")
    assert r.status_code == 200, r.text

    ev = eventos.listar()[0]
    assert ev["tipo"] == "acceso_servicios" and ev["usuario"] == "alumno02@example.org" and ev["rol"] == "Laboratorio"
    permitidos = policy_tables.servicios_permitidos(pm.POLITICA, "laboratorio")
    otorgados_texto, denegados_texto = ev["detalle"].split(" | denegados: ")
    otorgados = {s for s in otorgados_texto.removeprefix("permitidos: ").split(", ") if s and s != "(ninguno)"}
    denegados = {s for s in denegados_texto.split(", ") if s and s != "(ninguno)"}
    assert otorgados == {s for s, ok in permitidos.items() if ok}
    assert denegados == {s for s, ok in permitidos.items() if not ok}


def test_las_rutas_exigen_token(panel):
    assert panel["http"].get("/panel/roles").status_code == 401
    assert panel["http"].post("/panel/roles/lab", json={"servicios": ["print_server"], "acceso": ["ascenso"]}).status_code == 401
    assert panel["http"].delete("/panel/cuentas/x").status_code == 401


def test_la_lista_de_equipos_trae_la_ubicacion_y_omite_los_de_switches_que_no_existen(panel, monkeypatch):
    async def solo(*a):
        return ["of:1"]
    monkeypatch.setattr(pm.policy_tables, "dispositivos", solo)
    equipos = panel["http"].get("/panel/roles", headers=panel["cab"]).json()["equipos"]
    assert {e["usuario"] for e in equipos} == {"alumno01", "alumno02"} and all(e["switch"] == "of:1" for e in equipos)

    async def otro(*a):
        return ["of:otro"]
    monkeypatch.setattr(pm.policy_tables, "dispositivos", otro)
    assert panel["http"].get("/panel/roles", headers=panel["cab"]).json()["equipos"] == []


def test_ajustar_los_servicios_de_un_rol_actual_y_restaurarlo(panel):
    antes = roles_propios.servicios_actuales(pm.POLITICA, "alumno")
    assert "print_server" not in antes
    r = panel["http"].post("/panel/roles-base/alumno", json={"servicios": ["virtual_library", "print_server"], "acceso": []}, headers=panel["cab"])
    assert r.status_code == 200, r.text
    assert panel["rehechas"][-1] == pm.POLITICA["roles"]["alumno"]["tabla"]
    assert roles_propios.servicios_actuales(pm.POLITICA, "alumno") == ["print_server", "virtual_library"]
    datos = panel["http"].get("/panel/roles", headers=panel["cab"]).json()["base"]
    assert next(b for b in datos if b["rol"] == "alumno") == {"rol": "alumno", "tabla": 20, "servicios": ["print_server", "virtual_library"], "ajustado": True}
    assert policy_tables.servicios_permitidos(pm.POLITICA, "student")["print_server"] is True
    efectiva = panel["http"].get("/policy/efectiva").json()
    assert efectiva["matriz"]["student"]["print_server"] is True and next(x for x in efectiva["roles"] if x["rol"] == "alumno")["ajustado"] is True
    assert panel["http"].get("/policy/propios").json()["ajustes"] == {"alumno": {"servicios": ["print_server", "virtual_library"]}}
    assert panel["http"].delete("/panel/roles-base/alumno", headers=panel["cab"]).status_code == 200
    assert roles_propios.servicios_actuales(pm.POLITICA, "alumno") == antes
    assert panel["http"].delete("/panel/roles-base/alumno", headers=panel["cab"]).status_code == 404


def test_los_ajustes_no_tocan_lo_que_no_debe(panel):
    for rol, cuerpo in (("superadmin", ["print_server"]), ("laboratorio", ["print_server"]), ("alumno", ["admin_panel"]), ("alumno", ["network_management"]), ("alumno", ["no_existe"])):
        r = panel["http"].post(f"/panel/roles-base/{rol}", json={"servicios": cuerpo, "acceso": []}, headers=panel["cab"])
        assert r.status_code == 400, (rol, cuerpo)
    # el soporte conserva network_management aunque se le ajuste el resto, y un ajuste no borra los roles propios
    _crear_rol(panel)
    assert panel["http"].post("/panel/roles-base/soporte", json={"servicios": ["print_server"], "acceso": []}, headers=panel["cab"]).status_code == 200
    assert policy_tables.servicios_permitidos(pm.POLITICA, "administrator")["network_management"] is True
    assert policy_tables.servicios_permitidos(pm.POLITICA, "laboratorio") == {"virtual_library": True, "print_server": True}
    assert roles_propios.leer(os.environ["ROLES_PATH"]).keys() == {"laboratorio"}


def test_el_mapper_entrega_lo_esperado_con_los_roles_propios(panel):
    _crear_rol(panel)
    tabla = pm.POLITICA["roles"]["laboratorio"]["tabla"]
    esperados = panel["http"].get("/policy/esperados/of:0000e6925d87354b").json()["flujos"]
    assert any(f["tableId"] == tabla for f in esperados)
    por_rol = panel["http"].get("/policy/por-rol").json()
    assert {"docente", "alumno", "laboratorio"} <= set(por_rol["roles"]) and all(f["tableId"] == tabla for f in por_rol["roles"]["laboratorio"])


def test_la_politica_efectiva_incluye_los_roles_propios(panel):
    _crear_rol(panel)
    efectiva = panel["http"].get("/policy/efectiva").json()
    assert next(r for r in efectiva["roles"] if r["rol"] == "laboratorio") == {"rol": "laboratorio", "matriz": "laboratorio", "tabla": pm.POLITICA["roles"]["laboratorio"]["tabla"], "propio": True, "ajustado": False}
    assert efectiva["matriz"]["laboratorio"]["print_server"] is True and efectiva["matriz"]["laboratorio"]["grade_system"] is None
