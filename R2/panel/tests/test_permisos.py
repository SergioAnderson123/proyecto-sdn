"""Permisos por usuario en el panel: solo el equipo superadmin (nunca el túnel), con el token del Policy Mapper; todo lo demás sigue siendo de solo lectura."""
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
import panel as p  # noqa: E402
from permisos import Permisos  # noqa: E402
from test_panel import AHORA, IP_ADMIN, pedir, recolector  # noqa: E402

MAPPER = "http://mapper.invalido:5000"
JSON = {"Content-Type": "application/json"}
TOKEN = {"Authorization": "Bearer t0k"}


@pytest.fixture()
def servidor():
    abiertos = []

    def _levantar(ip=IP_ADMIN, respuesta=(200, {"ok": True})):
        llamadas = []

        def llamar(metodo, url, cuerpo=None, token=""):
            llamadas.append((metodo, url, cuerpo, token))
            return respuesta
        rec, h, _ = recolector()
        rec.ciclo()
        manejador = p.hacer_manejador(rec, h, ("superadmin",), reloj=lambda: AHORA, ip_de=lambda m: ip, permisos=Permisos(MAPPER, llamar))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), manejador)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        abiertos.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}", llamadas
    yield _levantar
    for s in abiertos:
        s.shutdown()
        s.server_close()


def _json(r):
    return json.loads(r[2].decode())


def test_el_superadmin_inicia_sesion_y_el_panel_reenvia_al_mapper(servidor):
    base, llamadas = servidor(respuesta=(200, {"token": "t0k", "usuario": "superadmin01"}))
    assert _json(pedir(base + "/api/admin/estado"))["puede_editar"] is True
    r = pedir(base + "/api/admin/login", "POST", JSON, json.dumps({"usuario": "superadmin01", "clave": "x1"}).encode())
    assert r[0] == 200 and _json(r)["token"] == "t0k"
    assert llamadas == [("POST", MAPPER + "/panel/login", {"usuario": "superadmin01", "clave": "x1"}, "")]


def test_alta_y_baja_de_una_excepcion_van_con_el_token(servidor):
    base, llamadas = servidor()
    alta = {"usuario": "profesor01", "servicios": ["student_records"], "motivo": " Matricula ", "hasta": None}
    assert pedir(base + "/api/admin/excepciones", "POST", {**JSON, **TOKEN}, json.dumps(alta).encode())[0] == 200
    assert pedir(base + "/api/admin/excepciones?usuario=profesor01", "DELETE", TOKEN)[0] == 200
    assert llamadas == [("POST", MAPPER + "/panel/excepciones/profesor01", {"servicios": ["student_records"], "motivo": "Matricula", "hasta": None}, "t0k"),
                        ("DELETE", MAPPER + "/panel/excepciones/profesor01", None, "t0k")]


def test_desde_el_tunel_local_no_se_edita_ni_se_intenta_el_login(servidor):
    base, llamadas = servidor(ip="127.0.0.1")
    assert _json(pedir(base + "/api/admin/estado"))["puede_editar"] is False
    assert pedir(base + "/api/admin/login", "POST", JSON, b'{"usuario":"superadmin01","clave":"x1"}')[0] == 403
    assert pedir(base + "/api/admin/excepciones", "GET", TOKEN)[0] == 403
    assert pedir(base + "/api/admin/excepciones?usuario=profesor01", "DELETE", TOKEN)[0] == 403
    assert llamadas == []


def test_sin_token_no_hay_cambios_y_lo_que_no_es_permisos_sigue_siendo_solo_lectura(servidor):
    base, llamadas = servidor()
    assert pedir(base + "/api/admin/excepciones", "GET")[0] == 401
    assert pedir(base + "/api/sesiones", "POST", JSON, b"{}")[0] == 405
    assert pedir(base + "/sessions/revoke", "POST", JSON, b"{}")[0] == 405
    assert pedir(base + "/api/admin/excepciones", "PUT", TOKEN, b"{}")[0] == 405
    assert llamadas == []


@pytest.mark.parametrize("cuerpo", [{"usuario": "../sessions/revoke", "servicios": ["a"], "motivo": "m"}, {"usuario": "p", "servicios": [], "motivo": "m"},
                                    {"usuario": "p", "servicios": ["a"], "motivo": " "}, {"usuario": "p", "servicios": ["a"], "motivo": "m", "hasta": "mañana"}])
def test_datos_no_validos_no_llegan_al_mapper(servidor, cuerpo):
    base, llamadas = servidor()
    assert pedir(base + "/api/admin/excepciones", "POST", {**JSON, **TOKEN}, json.dumps(cuerpo).encode())[0] == 400
    assert llamadas == []


def test_un_formulario_que_no_es_json_se_rechaza_y_el_error_del_mapper_se_muestra(servidor):
    base, llamadas = servidor(respuesta=(401, {"error": "Usuario o contraseña incorrectos"}))
    assert pedir(base + "/api/admin/login", "POST", {"Content-Type": "application/x-www-form-urlencoded"}, b"usuario=a&clave=b")[0] == 415
    assert llamadas == []
    r = pedir(base + "/api/admin/login", "POST", JSON, b'{"usuario":"superadmin01","clave":"mala"}')
    assert r[0] == 401 and "incorrectos" in _json(r)["error"]


def test_roles_cuentas_y_equipos_se_reenvian_con_el_token_y_nunca_desde_el_tunel(servidor):
    base, llamadas = servidor()
    c = {**JSON, **TOKEN}
    assert pedir(base + "/api/admin/roles", "GET", TOKEN)[0] == 200
    assert pedir(base + "/api/admin/roles", "POST", c, json.dumps({"nombre": "lab", "servicios": ["a"], "acceso": ["ascenso"]}).encode())[0] == 200
    assert pedir(base + "/api/admin/cuentas", "POST", c, json.dumps({"usuario": "v1x", "clave": "12345678", "rol": "lab"}).encode())[0] == 200
    assert pedir(base + "/api/admin/equipos", "POST", c, b'{"usuario":"alumno02","rol":"lab"}')[0] == 200
    assert pedir(base + "/api/admin/cuentas?usuario=v1x", "DELETE", TOKEN)[0] == 200
    assert pedir(base + "/api/admin/roles?nombre=lab", "DELETE", TOKEN)[0] == 200
    assert [(m, u.replace(MAPPER, "")) for m, u, _, _ in llamadas] == [("GET", "/panel/roles"), ("POST", "/panel/roles/lab"), ("POST", "/panel/cuentas"),
                                                                       ("POST", "/panel/equipos/alumno02"), ("DELETE", "/panel/cuentas/v1x"), ("DELETE", "/panel/roles/lab")]
    assert all(t == "t0k" for *_, t in llamadas)
    llamadas.clear()
    assert pedir(base + "/api/admin/cuentas", "POST", c, b'{"usuario":"../x","clave":"12345678","rol":"lab"}')[0] == 400
    assert pedir(base + "/api/admin/cuentas", "POST", c, b'{"usuario":"v1x","clave":"corta","rol":"lab"}')[0] == 400
    assert pedir(base + "/api/admin/roles", "GET")[0] == 401 and llamadas == []
    tunel, otras = servidor(ip="127.0.0.1")
    assert pedir(tunel + "/api/admin/roles", "GET", TOKEN)[0] == 403 and otras == []


def test_ajustes_de_roles_actuales_se_reenvian_con_el_token_y_la_politica_en_vivo(servidor):
    base, llamadas = servidor()
    c = {**JSON, **TOKEN}
    assert pedir(base + "/api/admin/rolesbase", "POST", c, json.dumps({"nombre": "alumno", "servicios": ["print_server"]}).encode())[0] == 200
    assert pedir(base + "/api/admin/rolesbase?nombre=alumno", "DELETE", TOKEN)[0] == 200
    assert [(m, u.replace(MAPPER, ""), cu) for m, u, cu, _ in llamadas] == [("POST", "/panel/roles-base/alumno", {"servicios": ["print_server"], "acceso": []}),
                                                                           ("DELETE", "/panel/roles-base/alumno", None)]
    assert pedir(base + "/api/admin/rolesbase", "POST", c, b'{"nombre":"alumno","servicios":"print_server"}')[0] == 400
    assert pedir(base + "/api/admin/rolesbase", "POST", {**JSON}, b'{"nombre":"alumno","servicios":[]}')[0] == 401


def test_la_politica_en_vivo_solo_se_acepta_si_tiene_la_forma_esperada():
    ok = {"roles": [{"rol": "alumno", "matriz": "student", "tabla": 20}], "matriz": {"student": {"print_server": True}}}
    assert Permisos(MAPPER, lambda m, u, c=None, t="": (200, ok)).efectiva() == ok
    assert Permisos(MAPPER, lambda m, u, c=None, t="": (200, {"roles": "x"})).efectiva() is None
    assert Permisos(MAPPER, lambda m, u, c=None, t="": (502, {"error": "x"})).efectiva() is None
