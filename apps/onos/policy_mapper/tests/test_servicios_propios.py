"""Servicios creados desde el panel: la capa sobre la política y las rutas del mapper (mismo patrón que roles_propios)."""
import copy
import os
import sys

import pytest

pytest.importorskip("fastapi")

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
import policy_mapper as pm  # noqa: E402
import policy_tables  # noqa: E402
import servicios_propios  # noqa: E402
from test_excepciones_y_panel import mundo, _token_panel  # noqa: E402,F401


@pytest.fixture
def politica():
    return policy_tables.cargar_politica()


@pytest.fixture
def panel(mundo, monkeypatch, tmp_path):
    monkeypatch.setenv("SERVICIOS_PATH", str(tmp_path / "servicios.yaml"))
    monkeypatch.setattr(pm, "POLITICA", copy.deepcopy(pm.POLITICA))
    rehechas = []

    async def rehacer(tablas):
        rehechas.append(set(tablas))
    monkeypatch.setattr(pm, "_rehacer_tablas", rehacer)
    mundo["cab"] = {"Authorization": f"Bearer {_token_panel(mundo)}"}
    mundo["rehechas"] = rehechas
    return mundo


def _crear_servicio(panel, nombre="laboratorio_virtual", ip="10.0.0.50", tcp=8110, acceso=("docente", "alumno")):
    return panel["http"].post(f"/panel/servicios/{nombre}", json={"ip": ip, "tcp": tcp, "acceso": list(acceso)}, headers=panel["cab"])


# ------------------------------------------------------------------ la capa sobre la politica
def test_un_servicio_propio_solo_lo_alcanzan_los_roles_elegidos(politica):
    d = servicios_propios.definir(politica, {}, "laboratorio_virtual", "10.0.0.50", 8110, ["alumno"])
    servicios_propios.aplicar(politica, {"laboratorio_virtual": d})
    assert politica["services"]["laboratorio_virtual"] == {"ip": "10.0.0.50", "tcp": 8110}
    assert policy_tables.servicios_permitidos(politica, "student")["laboratorio_virtual"] is True
    assert policy_tables.servicios_permitidos(politica, "professor").get("laboratorio_virtual") is not True


@pytest.mark.parametrize("nombre,ip,tcp,acceso", [
    ("virtual_library", "10.0.0.50", 8110, ["alumno"]),      # ya existe en policy.yaml
    ("A B", "10.0.0.50", 8110, ["alumno"]),                  # nombre inválido
    ("lab", "no-es-ip", 8110, ["alumno"]),                   # ip inválida
    ("lab", "10.0.0.50", 0, ["alumno"]),                     # puerto fuera de rango
    ("lab", "10.0.0.50", 70000, ["alumno"]),                 # puerto fuera de rango
    ("lab", "10.0.0.50", 8110, []),                          # sin acceso
    ("lab", "10.0.0.50", 8110, ["superadmin"]),              # superadmin no se elige aquí (ya alcanza todo)
    ("lab", "10.0.0.50", 8110, ["no_existe"]),
])
def test_altas_no_validas(politica, nombre, ip, tcp, acceso):
    with pytest.raises(servicios_propios.ServicioInvalido):
        servicios_propios.definir(politica, {}, nombre, ip, tcp, acceso)


def test_nunca_pisa_un_servicio_de_policy_yaml(politica):
    propios = {"virtual_library": {"ip": "9.9.9.9", "tcp": 1, "acceso": ["alumno"]}}
    servicios_propios.aplicar(politica, propios)
    assert politica["services"]["virtual_library"]["ip"] != "9.9.9.9"   # el de policy.yaml queda intacto


# ------------------------------------------------------------------ rutas del mapper
def test_crear_listar_y_borrar_servicio_por_el_panel(panel):
    r = _crear_servicio(panel)
    assert r.status_code == 200, r.text
    tabla_docente = pm.POLITICA["roles"]["docente"]["tabla"]
    tabla_alumno = pm.POLITICA["roles"]["alumno"]["tabla"]
    assert panel["rehechas"][-1] == {tabla_docente, tabla_alumno}
    assert policy_tables.servicios_permitidos(pm.POLITICA, "professor")["laboratorio_virtual"] is True
    assert policy_tables.servicios_permitidos(pm.POLITICA, "student")["laboratorio_virtual"] is True

    listado = panel["http"].get("/panel/servicios", headers=panel["cab"]).json()
    assert listado["servicios"] == [{"nombre": "laboratorio_virtual", "ip": "10.0.0.50", "tcp": 8110, "acceso": ["alumno", "docente"]}]
    assert "superadmin" not in listado["roles"] and {"docente", "alumno"} <= set(listado["roles"])

    assert panel["http"].get("/policy/propios", headers=panel["cab"]).json()["servicios"] == servicios_propios.leer(os.environ["SERVICIOS_PATH"])

    assert panel["http"].delete("/panel/servicios/laboratorio_virtual", headers=panel["cab"]).status_code == 200
    assert policy_tables.servicios_permitidos(pm.POLITICA, "student").get("laboratorio_virtual") is not True
    assert panel["http"].delete("/panel/servicios/laboratorio_virtual", headers=panel["cab"]).status_code == 404


def test_reemplazar_un_servicio_propio_cambia_su_acceso(panel):
    _crear_servicio(panel, acceso=("alumno",))
    assert policy_tables.servicios_permitidos(pm.POLITICA, "professor").get("laboratorio_virtual") is not True
    r = _crear_servicio(panel, acceso=("docente",))
    assert r.status_code == 200, r.text
    assert policy_tables.servicios_permitidos(pm.POLITICA, "professor")["laboratorio_virtual"] is True
    assert policy_tables.servicios_permitidos(pm.POLITICA, "student").get("laboratorio_virtual") is not True


def test_alta_invalida_por_el_panel_devuelve_400(panel):
    r = panel["http"].post("/panel/servicios/virtual_library", json={"ip": "10.0.0.50", "tcp": 8110, "acceso": ["alumno"]}, headers=panel["cab"])
    assert r.status_code == 400


def test_las_rutas_exigen_token(panel):
    assert panel["http"].get("/panel/servicios").status_code in (401, 403)
    assert panel["http"].post("/panel/servicios/laboratorio_virtual", json={"ip": "10.0.0.50", "tcp": 8110, "acceso": ["alumno"]}).status_code in (401, 403)
    assert panel["http"].delete("/panel/servicios/laboratorio_virtual").status_code in (401, 403)
