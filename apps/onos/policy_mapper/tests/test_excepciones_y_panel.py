"""Reemplaza a test_permisos_usuario.py (mecanismo permisos_usuario, retirado): cubre lo que vino en su lugar al
portar topologia14-deploy (ver docs/PENDIENTES_PORTAL_SUPERADMIN_2026-12-06.md):

 - rol_de_802_1x(): el rol de una sesion 802.1X sale de policy.yaml, no de un if por rol (ahora admite `superadmin`,
   rechaza `invitado` aunque figure en `roles`).
 - excepciones.py: instalacion y retiro de los flujos de excepcion por cuenta, junto con el flujo de sesion.
 - /panel/login, /panel/excepciones/*: login restringido al rol superadmin (via `panel.grupos`, separado de
   `portal.grupos`) y alta/baja de excepciones por cuenta.
"""
import os
import sys
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eventos  # noqa: E402
import excepciones  # noqa: E402
import policy_mapper as pm  # noqa: E402
from session_manager import ActiveSession, session_store  # noqa: E402

MAC = "fa:16:3e:39:6e:97"
DPID = "of:00001a749039894a"
PROFE = "profesor02@example.org"
GRUPOS = {"profesor02": ["profesor"], "alumno02": ["alumno"], "admin-eq": ["superadmin"]}


@pytest.fixture
def mundo(monkeypatch, tmp_path):
    """Sin LDAP, ONOS ni red; las excepciones se leen/escriben en un excepciones.yaml de prueba, no el del repo."""
    r = {"inyectados": [], "borrados": [], "negras": [], "n": 0}

    async def inyectar(dpid, port, mac, vlan):
        r["n"] += 1
        r["inyectados"].append((dpid, str(port), mac, vlan))
        return f"flujo-{r['n']}"

    async def inyectar_excepcion(dpid, flow_payload):
        r["n"] += 1
        r["inyectados"].append((dpid, "excepcion", flow_payload, None))
        return f"flujo-{r['n']}"

    async def borrar(dpid, flow_id):
        r["borrados"].append((dpid, flow_id))

    async def negra(dpid, port, mac, idle_timeout=300):
        r["negras"].append((dpid, port, mac, idle_timeout))

    async def ubicar(mac, url, auth):
        return (DPID, "2")

    async def ubicaciones(mac):
        return [(DPID, "2")]

    async def sin_faltantes(*a, **k):
        return []

    monkeypatch.setattr(pm, "inyectar_flujo_tabla_0", inyectar)
    monkeypatch.setattr(pm, "inyectar_flujo", inyectar_excepcion)
    monkeypatch.setattr(pm, "eliminar_flujo_onos", borrar)
    monkeypatch.setattr(pm, "inyectar_blacklist_temporal", negra)
    monkeypatch.setattr(pm, "ubicaciones_aaa", ubicaciones)
    monkeypatch.setattr(pm.portal_auth, "autenticar_ldap", lambda u, c: GRUPOS.get(u) if c == "clave" else None)
    monkeypatch.setattr(pm.portal_auth, "ubicar_host", ubicar)
    monkeypatch.setattr(pm.portal_auth, "usuarios_de_grupos", lambda grupos: ["profesor01", "profesor02"] if list(grupos) == ["profesor"] else [])
    monkeypatch.setattr(pm.policy_tables, "faltantes", sin_faltantes)

    # excepciones.yaml de prueba: nunca el del repo. EXCEPCIONES_PATH la gana a la ruta junto a policy.yaml real
    # (excepciones.ruta_excepciones), tanto para pm._ruta_excepciones() como para policy_tables.cargar_politica().
    ruta_exc = tmp_path / "excepciones.yaml"
    monkeypatch.setenv("EXCEPCIONES_PATH", str(ruta_exc))

    session_store.remove_session(MAC)
    eventos.limpiar()
    pm._candados_por_usuario.clear()
    r["http"] = TestClient(pm.app)
    yield r
    session_store.remove_session(MAC)
    # las excepciones activadas via POLITICA directamente (sin pasar por el archivo) se limpian entre pruebas
    pm.POLITICA.pop("excepciones", None)


def _login(mundo, usuario, clave="clave", mac=MAC):
    return mundo["http"].post("/portal/login", json={"usuario": usuario, "clave": clave, "mac": mac})


def _base_alumno(mac=MAC):
    """Sesion 802.1X de un equipo con rol Alumno: `profesor` solo entra por el portal subiendo este equipo
    (ascenso), no esta en `portal.login_directo`."""
    session_store.register_session(ActiveSession(username="alumno01@example.org", mac=mac, dpid=DPID, port="2",
                                                  vlan=20, rol="Alumno", flow_id="flujo-base", metodo="802.1X"))


def _webhook(mundo, usuario, rol, mac=MAC, dpid=DPID, port="2"):
    cuerpo = {"TLS-Client-Cert-Common-Name": {"type": "string", "value": [usuario]},
              "User-Name": {"type": "string", "value": [usuario]}}
    cabeceras = {"X-Rol-LDAP": rol, "X-MAC-LDAP": mac, "X-DPID-LDAP": dpid, "X-Port-LDAP": port}
    return mundo["http"].post("/webhook", json=cuerpo, headers=cabeceras)


def _onos_con(monkeypatch, usuario, mac=MAC, dpid=DPID, port="2"):
    class _Resp:
        status_code = 200

        def __init__(self, cuerpo):
            self._cuerpo = cuerpo

        def json(self):
            return self._cuerpo

    entrada = {"username": usuario, "connectPoint": f"{dpid}/{port}", "macAddress": mac.upper(), "authState": "AUTHORIZED_STATE"}

    async def get_falso(self, url, auth=None, timeout=None):
        return _Resp({"entries": [entrada]})
    monkeypatch.setattr(pm.httpx.AsyncClient, "get", get_falso)
    pm._cache_aaa_tabla = None
    pm._cache_aaa_hasta = 0.0


# ------------------------------------------------------------------ rol_de_802_1x(): sale de policy.yaml, no de un if

def test_rol_de_802_1x_resuelve_por_coincidencia_exacta_con_la_politica():
    for rol, tabla, nombre in (("docente", 10, "Docente"), ("alumno", 20, "Alumno"),
                               ("soporte", 40, "Administrador"), ("superadmin", 45, "Superadmin")):
        assert pm.rol_de_802_1x(pm.POLITICA, rol) == (tabla, nombre)


def test_rol_de_802_1x_rechaza_invitado_aunque_este_en_roles():
    assert "invitado" in pm.POLITICA["roles"]        # existe en la politica...
    assert pm.rol_de_802_1x(pm.POLITICA, "invitado") is None   # ...pero no entra por 802.1X


def test_rol_de_802_1x_rechaza_un_rol_desconocido():
    assert pm.rol_de_802_1x(pm.POLITICA, "rol_que_no_existe") is None
    assert pm.rol_de_802_1x(pm.POLITICA, "") is None


def test_rol_de_802_1x_no_hace_match_por_subcadena():
    """Antes era `if "docente" in rol`: un rol que CONTUVIERA "docente" como subcadena no debe colarse."""
    assert pm.rol_de_802_1x(pm.POLITICA, "docentex") is None
    assert pm.rol_de_802_1x(pm.POLITICA, "ex-docente") is None


# ------------------------------------------------------------------ el superadmin ahora SI entra por 802.1X (webhook)

def test_el_superadmin_se_autentica_por_802_1x(mundo, monkeypatch):
    _onos_con(monkeypatch, "admin-eq@example.org")
    r = _webhook(mundo, "admin-eq@example.org", "superadmin")
    assert r.status_code == 200, r.text
    assert r.json()["Tunnel-Private-Group-Id"] == "45"
    ses = session_store.get_by_mac(MAC)
    assert ses.rol == "Superadmin" and ses.vlan == 45


def test_el_invitado_no_se_autentica_por_802_1x(mundo, monkeypatch):
    _onos_con(monkeypatch, "guest01@example.org")
    r = _webhook(mundo, "guest01@example.org", "invitado")
    assert r.status_code == 403 and "Rol sin acceso autorizado" in r.json()["detail"]
    assert session_store.get_by_mac(MAC) is None


# ------------------------------------------------------------------ excepciones.py: instalar y retirar junto con la sesion

def _con_excepcion(servicios=("student_records",), motivo="prueba", hasta=None, roles=("docente",)):
    """`hasta`, si se da, ya como `date` (la forma normalizada que deja excepciones.validar(), no un string crudo)."""
    entrada = {"usuario": "profesor02", "servicios": list(servicios), "motivo": motivo, "hasta": hasta}
    pm.POLITICA["excepciones"] = {"roles": list(roles), "no_excepcionables": ["network_management"], "lista": [entrada]}


def test_el_login_del_portal_instala_el_flujo_de_la_excepcion_junto_al_de_sesion(mundo):
    _con_excepcion()
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    ses = session_store.get_by_mac(MAC)
    assert ses.excepcion_flow_ids == ["flujo-2"]
    assert len(mundo["inyectados"]) == 2        # el de sesion (tabla 10, ascenso) y el de la excepcion (student_records)


def test_cerrar_sesion_borra_tambien_los_flujos_de_la_excepcion(mundo):
    _con_excepcion()
    _base_alumno()
    _login(mundo, "profesor02")
    flujo_sesion = session_store.get_by_mac(MAC).flow_id
    r = mundo["http"].post("/portal/logout", json={"mac": MAC})
    assert r.json()["status"] == "cerrada"
    vistos = {f for _, f in mundo["borrados"]}
    assert {flujo_sesion, "flujo-2"} <= vistos


def test_un_rol_no_admitido_por_la_excepcion_no_instala_ningun_flujo_de_mas(mundo):
    _con_excepcion(roles=("soporte",))   # la excepcion es solo para cuentas con rol soporte, no docente
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    ses = session_store.get_by_mac(MAC)
    assert ses.excepcion_flow_ids == [] and len(mundo["inyectados"]) == 1


def test_una_excepcion_vencida_no_se_instala(mundo):
    import datetime as dt
    _con_excepcion(hasta=dt.date(2000, 1, 1))
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    assert session_store.get_by_mac(MAC).excepcion_flow_ids == []


def test_sin_excepciones_yaml_no_se_instala_nada_de_mas(mundo):
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    assert session_store.get_by_mac(MAC).excepcion_flow_ids == []


# ------------------------------------------------------------------ /panel/login: solo el grupo superadmin (panel.grupos)

def test_panel_login_acepta_al_grupo_superadmin(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "admin-eq", "clave": "clave"})
    assert r.status_code == 200 and "token" in r.json()


def test_panel_login_rechaza_a_quien_no_sea_del_grupo_superadmin(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "profesor02", "clave": "clave"})
    assert r.status_code == 403 and "superadmin" in r.json()["detail"]


def test_panel_login_rechaza_clave_incorrecta(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "admin-eq", "clave": "mala"})
    assert r.status_code == 401


def _token_panel(mundo):
    return mundo["http"].post("/panel/login", json={"usuario": "admin-eq", "clave": "clave"}).json()["token"]


# ------------------------------------------------------------------ /panel/excepciones/*

def test_get_excepciones_sin_archivo_devuelve_los_valores_por_defecto(mundo):
    token = _token_panel(mundo)
    r = mundo["http"].get("/panel/excepciones", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["roles"] == list(excepciones.ROLES_POR_DEFECTO)
    assert cuerpo["lista"] == []
    assert "grade_system" in cuerpo["services"]


def test_post_excepcion_la_da_de_alta_y_la_deja_ver_en_el_get(mundo):
    token = _token_panel(mundo)
    cab = {"Authorization": f"Bearer {token}"}
    r = mundo["http"].post("/panel/excepciones/profesor02", json={"servicios": ["student_records"], "motivo": "Coordinacion"}, headers=cab)
    assert r.status_code == 200, r.text
    r = mundo["http"].get("/panel/excepciones", headers=cab)
    lista = r.json()["lista"]
    assert lista == [{"usuario": "profesor02", "servicios": ["student_records"], "motivo": "Coordinacion", "hasta": None}]


def test_post_excepcion_invalida_devuelve_400_con_los_errores(mundo):
    token = _token_panel(mundo)
    cab = {"Authorization": f"Bearer {token}"}
    r = mundo["http"].post("/panel/excepciones/profesor02",
                           json={"servicios": ["network_management"], "motivo": "x"}, headers=cab)
    assert r.status_code == 400 and "no se puede abrir por excepcion" in r.json()["detail"].replace("ó", "o")


def test_post_excepcion_reinstala_de_inmediato_si_la_cuenta_tiene_sesion_activa(mundo):
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    assert session_store.get_by_mac(MAC).excepcion_flow_ids == []
    token = _token_panel(mundo)
    r = mundo["http"].post("/panel/excepciones/profesor02", json={"servicios": ["student_records"], "motivo": "y"},
                           headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert session_store.get_by_mac(MAC).excepcion_flow_ids != []


def test_delete_excepcion_la_quita_y_retira_el_flujo_de_la_sesion_activa(mundo):
    _base_alumno()
    r = _login(mundo, "profesor02")
    assert r.status_code == 200, r.text
    token = _token_panel(mundo)
    cab = {"Authorization": f"Bearer {token}"}
    mundo["http"].post("/panel/excepciones/profesor02", json={"servicios": ["student_records"], "motivo": "z"}, headers=cab)
    assert session_store.get_by_mac(MAC).excepcion_flow_ids != []
    r = mundo["http"].delete("/panel/excepciones/profesor02", headers=cab)
    assert r.status_code == 200
    assert session_store.get_by_mac(MAC).excepcion_flow_ids == []


def test_los_endpoints_de_excepciones_exigen_token_de_panel(mundo):
    assert mundo["http"].get("/panel/excepciones").status_code == 401
    assert mundo["http"].post("/panel/excepciones/profesor02", json={"servicios": ["student_records"], "motivo": "x"}).status_code == 401
    assert mundo["http"].delete("/panel/excepciones/profesor02").status_code == 401


def test_la_validacion_de_flujos_admite_el_app_id_como_texto(mundo, monkeypatch):
    """El REST real de ONOS devuelve appId como cadena: antes el panel respondia 500."""
    class Respuesta:
        status_code = 200

        def json(self):
            return {"flows": [{"id": "1", "appId": "org.campus.r2"}, {"id": "2", "appId": "org.onosproject.core"}]}

    async def get_falso(self, url, auth=None, timeout=None):
        return Respuesta()

    token = _token_panel(mundo)
    monkeypatch.setattr(pm.httpx.AsyncClient, "get", get_falso)
    r = mundo["http"].get(f"/panel/flows/{DPID}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert [f["id"] for f in r.json()["reales"]] == ["1"]


def test_el_panel_de_administracion_nunca_se_puede_dar_por_excepcion(mundo):
    cab = {"Authorization": f"Bearer {_token_panel(mundo)}"}
    assert "admin_panel" in mundo["http"].get("/panel/excepciones", headers=cab).json()["no_excepcionables"]
    r = mundo["http"].post("/panel/excepciones/profesor02", json={"servicios": ["admin_panel"], "motivo": "prueba"}, headers=cab)
    assert r.status_code == 400 and "admin_panel" in r.json()["detail"]
    with pytest.raises(ValueError):
        excepciones.flujos_excepcion(pm.POLITICA, DPID, 10, MAC, ["admin_panel"])


def test_la_lista_de_cuentas_son_las_del_grupo_de_los_roles_con_excepcion(mundo):
    cab = {"Authorization": f"Bearer {_token_panel(mundo)}"}
    assert mundo["http"].get("/panel/excepciones", headers=cab).json()["cuentas"] == ["profesor01", "profesor02"]


def test_el_get_dice_que_servicios_ya_tiene_el_rol(mundo):
    cab = {"Authorization": f"Bearer {_token_panel(mundo)}"}
    ya = mundo["http"].get("/panel/excepciones", headers=cab).json()["ya_del_rol"]
    assert "grade_system" in ya and "student_records" not in ya and "admin_panel" not in ya and "internet" not in ya
