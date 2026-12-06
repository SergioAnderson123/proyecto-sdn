"""permisos_usuario (policy.yaml) y el panel de administracion.

permisos_usuario: una excepcion puntual de un usuario sobre un servicio (permite uno que su rol niega, o niega uno
que su rol permite). Se instala como un flujo extra (PRIO_PERMISO_USUARIO, sobre PRIO_ROL) junto con el flujo
principal de su sesion -802.1X o portal- y se borra con ella; no es parte permanente de la tabla del switch.

El panel de administracion (solo el grupo LDAP `superadmin`) es quien las crea y borra en caliente: persiste en
policy.local.yaml y, si el usuario tiene sesion activa, reinstala sus flujos de inmediato (sin reiniciar el mapper).
"""
import os
import sys

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eventos  # noqa: E402
import policy_mapper as pm  # noqa: E402
from session_manager import ActiveSession, session_store  # noqa: E402

MAC = "fa:16:3e:39:6e:97"
DPID = "of:00001a749039894a"
ALUMNO = "alumno01@example.org"
GRUPOS = {"superadmin01": ["superadmin"], "alumno02": ["alumno"]}


class _Resp:
    status_code = 200

    def __init__(self, cuerpo):
        self._cuerpo = cuerpo

    def json(self):
        return self._cuerpo


def _onos_con(monkeypatch, usuario, mac=MAC, dpid=DPID, puerto="2"):
    entrada = {"username": usuario, "connectPoint": f"{dpid}/{puerto}", "macAddress": mac.upper(), "authState": "AUTHORIZED_STATE"}

    async def get_falso(self, url, auth=None, timeout=None):
        return _Resp({"entries": [entrada]})
    monkeypatch.setattr(pm.httpx.AsyncClient, "get", get_falso)
    pm._cache_aaa_tabla = None
    pm._cache_aaa_hasta = 0.0


def _webhook(http, usuario, mac=MAC, dpid=DPID, puerto="2", rol="alumno"):
    cuerpo = {"TLS-Client-Cert-Common-Name": {"type": "string", "value": [usuario]},
              "User-Name": {"type": "string", "value": [usuario]}}
    cabeceras = {"X-Rol-LDAP": rol, "X-MAC-LDAP": mac, "X-DPID-LDAP": dpid, "X-Port-LDAP": puerto}
    return http.post("/webhook", json=cuerpo, headers=cabeceras)


@pytest.fixture
def mundo(monkeypatch, tmp_path):
    r = {"inyectados": [], "borrados": [], "permisos_inyectados": [], "n": 0}

    async def inyectar(dpid, port, mac, vlan):
        r["n"] += 1
        r["inyectados"].append((dpid, str(port), mac, vlan))
        return f"flujo-{r['n']}"

    async def borrar(dpid, flow_id):
        r["borrados"].append((dpid, flow_id))

    async def inyectar_generico(dpid, payload):
        r["n"] += 1
        r["permisos_inyectados"].append((dpid, payload))
        return f"permiso-{r['n']}"

    async def sin_faltantes(*a, **k):
        return []

    local = tmp_path / "policy.local.yaml"

    def _politica_con_local():
        base = dict(pm.POLITICA)
        datos_local = yaml.safe_load(local.read_text(encoding="utf8")) if local.exists() else {}
        base["permisos_usuario"] = (datos_local or {}).get("permisos_usuario", {})
        return base

    monkeypatch.setattr(pm, "inyectar_flujo_tabla_0", inyectar)
    monkeypatch.setattr(pm, "eliminar_flujo_onos", borrar)
    monkeypatch.setattr(pm, "inyectar_flujo", inyectar_generico)
    monkeypatch.setattr(pm.policy_tables, "faltantes", sin_faltantes)
    monkeypatch.setattr(pm.policy_tables, "cargar_politica", lambda *a, **k: _politica_con_local())
    monkeypatch.setattr(pm, "_ruta_policy_local", lambda: str(local))
    monkeypatch.setattr(pm.portal_auth, "autenticar_ldap", lambda u, c: GRUPOS.get(u) if c == "clave" else None)
    monkeypatch.setattr(pm, "AGENTE_TOKEN", "tok")
    session_store.remove_session(MAC)
    eventos.limpiar()
    pm._panel_tokens.clear()
    pm._candados_por_usuario.clear()
    pm._cache_aaa_tabla = None
    pm._cache_aaa_hasta = 0.0
    r["local"] = local
    r["http"] = TestClient(pm.app)
    yield r
    session_store.remove_session(MAC)


# ------------------------------------------------------------------ instalacion/borrado junto con la sesion

def test_una_excepcion_se_instala_junto_con_la_sesion_802_1x(mundo, monkeypatch):
    monkeypatch.setitem(pm.POLITICA, "permisos_usuario", {ALUMNO: {"grade_system": True}})
    _onos_con(monkeypatch, ALUMNO)
    r = _webhook(mundo["http"], ALUMNO)
    assert r.status_code == 200, r.text
    ses = session_store.get_by_mac(MAC)
    assert ses.override_flow_ids == ["permiso-2"]           # permiso-2: el flujo principal fue "flujo-1"
    dpid, payload = mundo["permisos_inyectados"][0]
    assert dpid == DPID and payload["priority"] == pm.policy_tables.PRIO_PERMISO_USUARIO
    criterios = {c["type"]: c for c in payload["selector"]["criteria"]}
    assert criterios["ETH_SRC"]["mac"] == MAC and criterios["IPV4_DST"]["ip"] == "10.0.0.50/32"
    assert payload["treatment"]["instructions"]                                   # permitido: hay salida, no DROP


def test_un_usuario_sin_excepciones_no_instala_nada_extra(mundo, monkeypatch):
    _onos_con(monkeypatch, ALUMNO)
    r = _webhook(mundo["http"], ALUMNO)
    assert r.status_code == 200
    assert session_store.get_by_mac(MAC).override_flow_ids == [] and not mundo["permisos_inyectados"]


def test_el_logout_del_agente_borra_tambien_la_excepcion(mundo, monkeypatch):
    monkeypatch.setitem(pm.POLITICA, "permisos_usuario", {ALUMNO: {"grade_system": True}})
    _onos_con(monkeypatch, ALUMNO)
    _webhook(mundo["http"], ALUMNO)
    r = mundo["http"].post("/sessions/logout", json={"mac": MAC}, headers={"X-Agente-Token": "tok"})
    assert r.json()["status"] == "cerrada"
    assert (DPID, "flujo-1") in mundo["borrados"] and (DPID, "permiso-2") in mundo["borrados"]


def test_una_excepcion_que_niega_no_lleva_instrucciones_de_salida(mundo, monkeypatch):
    monkeypatch.setitem(pm.POLITICA, "permisos_usuario", {ALUMNO: {"virtual_library": False}})
    _onos_con(monkeypatch, ALUMNO)
    _webhook(mundo["http"], ALUMNO)
    _, payload = mundo["permisos_inyectados"][0]
    assert payload["treatment"]["instructions"] == []                              # DROP explicito


# ------------------------------------------------------------------ panel: login restringido al grupo superadmin

def test_panel_login_rechaza_a_quien_no_es_superadmin(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "alumno02", "clave": "clave"})
    assert r.status_code == 403 and "superadmin" in r.json()["detail"]


def test_panel_login_rechaza_credenciales_invalidas(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "superadmin01", "clave": "mala"})
    assert r.status_code == 401


def test_panel_login_admite_al_superadmin_y_devuelve_token(mundo):
    r = mundo["http"].post("/panel/login", json={"usuario": "superadmin01", "clave": "clave"})
    assert r.status_code == 200
    datos = r.json()
    assert datos["usuario"] == "superadmin01" and datos["token"]
    assert eventos.listar()[-1]["tipo"] == "admitido" and eventos.listar()[-1]["rol"] == "superadmin"


def _token_panel(http):
    r = http.post("/panel/login", json={"usuario": "superadmin01", "clave": "clave"})
    return r.json()["token"]


def test_los_endpoints_del_panel_exigen_token(mundo):
    assert mundo["http"].get("/panel/sessions").status_code == 401
    assert mundo["http"].get("/panel/sessions", headers={"Authorization": "Bearer lo-que-sea"}).status_code == 401


def test_el_logout_del_panel_invalida_el_token(mundo):
    http = mundo["http"]
    token = _token_panel(http)
    cab = {"Authorization": f"Bearer {token}"}
    assert http.get("/panel/sessions", headers=cab).status_code == 200
    http.post("/panel/logout", headers=cab)
    assert http.get("/panel/sessions", headers=cab).status_code == 401


# ------------------------------------------------------------------ panel: crear y borrar excepciones

def test_panel_crea_una_excepcion_y_la_persiste(mundo):
    http = mundo["http"]
    cab = {"Authorization": f"Bearer {_token_panel(http)}"}
    r = http.post("/panel/permisos/alumno03", json={"servicio": "grade_system", "permitido": True}, headers=cab)
    assert r.status_code == 200 and r.json()["permisos"] == {"grade_system": True}
    persistido = yaml.safe_load(mundo["local"].read_text(encoding="utf8"))
    assert persistido["permisos_usuario"]["alumno03"] == {"grade_system": True}


def test_panel_rechaza_un_servicio_desconocido(mundo):
    http = mundo["http"]
    cab = {"Authorization": f"Bearer {_token_panel(http)}"}
    r = http.post("/panel/permisos/alumno03", json={"servicio": "no_existe", "permitido": True}, headers=cab)
    assert r.status_code == 404


def test_panel_reinstala_de_inmediato_si_el_usuario_tiene_sesion_activa(mundo, monkeypatch):
    _onos_con(monkeypatch, ALUMNO)
    _webhook(mundo["http"], ALUMNO)                                    # alumno01 ya tiene sesion, sin excepciones
    assert session_store.get_by_mac(MAC).override_flow_ids == []
    http = mundo["http"]
    cab = {"Authorization": f"Bearer {_token_panel(http)}"}
    r = http.post("/panel/permisos/alumno01@example.org", json={"servicio": "grade_system", "permitido": True}, headers=cab)
    assert r.status_code == 200
    ses = session_store.get_by_mac(MAC)
    assert ses.override_flow_ids and ses.override_flow_ids[0].startswith("permiso-")


def test_panel_borra_una_excepcion_y_reinstala_la_sesion_sin_ella(mundo, monkeypatch):
    http = mundo["http"]
    cab = {"Authorization": f"Bearer {_token_panel(http)}"}
    http.post("/panel/permisos/alumno01@example.org", json={"servicio": "grade_system", "permitido": True}, headers=cab)
    _onos_con(monkeypatch, ALUMNO)
    _webhook(http, ALUMNO)
    assert session_store.get_by_mac(MAC).override_flow_ids            # tenia la excepcion al autenticar
    r = http.delete("/panel/permisos/alumno01@example.org/grade_system", headers=cab)
    assert r.status_code == 200 and r.json()["permisos"] == {}
    assert session_store.get_by_mac(MAC).override_flow_ids == []       # se reinstalo sin ella
    persistido = yaml.safe_load(mundo["local"].read_text(encoding="utf8"))
    assert persistido["permisos_usuario"]["alumno01@example.org"] == {}


# ------------------------------------------------------------------ panel: validacion visual

def test_panel_flows_compara_reales_contra_esperados(mundo, monkeypatch):
    async def get_falso(self, url, auth=None, timeout=None):
        return _Resp({"flows": [{"deviceId": DPID, "appId": {"name": pm.policy_tables.APP_ID}, "priority": 1}]})
    monkeypatch.setattr(pm.httpx.AsyncClient, "get", get_falso)
    http = mundo["http"]
    cab = {"Authorization": f"Bearer {_token_panel(http)}"}
    r = http.get(f"/panel/flows/{DPID}", headers=cab)
    assert r.status_code == 200
    datos = r.json()
    assert datos["total_reales"] == 1 and datos["total_esperados"] > 0
