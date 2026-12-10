"""Partes de portal_auth.py que no dialan LDAP de verdad: roles por grupo, ubicacion por MAC/IP con ONOS y su cache."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import portal_auth as pa  # noqa: E402

POLITICA = {"portal": {"grupos": {"profesor": "docente", "alumno": "alumno"}},
            "panel": {"grupos": {"superadmin": "superadmin"}}}


def test_rol_de_grupos_devuelve_el_primero_que_este_en_la_tabla():
    assert pa.rol_de_grupos(POLITICA, ["invitado", "profesor", "alumno"]) == "docente"


def test_rol_de_grupos_none_si_ningun_grupo_esta_en_la_tabla():
    assert pa.rol_de_grupos(POLITICA, ["invitado"]) is None
    assert pa.rol_de_grupos(POLITICA, []) is None


def test_rol_de_panel_usa_su_propia_tabla_no_la_del_portal():
    assert pa.rol_de_panel(POLITICA, ["superadmin"]) == "superadmin"
    assert pa.rol_de_panel(POLITICA, ["profesor"]) is None    # esta en portal.grupos, no en panel.grupos


class _RespuestaFalsa:
    def __init__(self, status_code, cuerpo=None):
        self.status_code = status_code
        self._cuerpo = cuerpo

    def json(self):
        return self._cuerpo


def test_elegir_mac_con_un_solo_host_que_tiene_la_ip():
    hosts = [{"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.5"]}, {"mac": "AA:BB:CC:00:00:02", "ipAddresses": ["10.0.1.6"]}]
    assert pa.elegir_mac(hosts, "10.0.1.5") == "aa:bb:cc:00:00:01"


def test_elegir_mac_ninguno_con_esa_ip():
    assert pa.elegir_mac([{"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.6"]}], "10.0.1.5") is None


def test_elegir_mac_ambiguo_si_dos_hosts_distintos_tienen_la_misma_ip():
    hosts = [{"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.5"]}, {"mac": "AA:BB:CC:00:00:02", "ipAddresses": ["10.0.1.5"]}]
    assert pa.elegir_mac(hosts, "10.0.1.5") is None


def test_elegir_mac_no_ambiguo_si_el_mismo_host_aparece_repetido():
    hosts = [{"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.5"]}, {"mac": "aa:bb:cc:00:00:01", "ipAddresses": ["10.0.1.5"]}]
    assert pa.elegir_mac(hosts, "10.0.1.5") == "aa:bb:cc:00:00:01"


def test_elegir_mac_ignora_hosts_con_forma_invalida():
    assert pa.elegir_mac([{"ipAddresses": ["10.0.1.5"]}, None, {"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.5"]}], "10.0.1.5") == "aa:bb:cc:00:00:01"


def test_elegir_mac_con_lista_vacia_o_none():
    assert pa.elegir_mac([], "10.0.1.5") is None
    assert pa.elegir_mac(None, "10.0.1.5") is None


def test_ubicar_host_devuelve_dpid_y_puerto(monkeypatch):
    async def get_falso(self, url, auth=None, timeout=None):
        return _RespuestaFalsa(200, {"locations": [{"elementId": "of:1", "port": 3}]})
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", get_falso)
    assert asyncio.run(pa.ubicar_host("aa:bb:cc:00:00:01", "http://onos", ("onos", "rocks"))) == ("of:1", "3")


def test_ubicar_host_none_si_onos_no_conoce_la_mac(monkeypatch):
    async def get_falso(self, url, auth=None, timeout=None):
        return _RespuestaFalsa(404)
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", get_falso)
    assert asyncio.run(pa.ubicar_host("aa:bb:cc:00:00:01", "http://onos", ("onos", "rocks"))) is None


def test_ubicar_host_none_si_onos_no_responde(monkeypatch):
    async def falla(self, url, auth=None, timeout=None):
        raise pa.httpx.ConnectError("sin red")
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", falla)
    assert asyncio.run(pa.ubicar_host("aa:bb:cc:00:00:01", "http://onos", ("onos", "rocks"))) is None


def test_mac_de_ip_rechaza_una_ip_mal_formada(monkeypatch):
    def nunca(self, url, auth=None, timeout=None):
        raise AssertionError("no debió llamar a ONOS con una IP invalida")
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", nunca)
    pa._hosts_cache.update(t=None, hosts=[])
    assert asyncio.run(pa.mac_de_ip("no-es-una-ip", "http://onos", ("onos", "rocks"))) is None


def test_mac_de_ip_encuentra_la_mac_y_cachea_la_lista_de_hosts(monkeypatch):
    pa._hosts_cache.update(t=None, hosts=[])
    llamadas = {"n": 0}

    async def get_falso(self, url, auth=None, timeout=None):
        llamadas["n"] += 1
        return _RespuestaFalsa(200, {"hosts": [{"mac": "AA:BB:CC:00:00:01", "ipAddresses": ["10.0.1.5"]}]})
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", get_falso)

    reloj = {"t": 0.0}
    assert asyncio.run(pa.mac_de_ip("10.0.1.5", "http://onos", ("onos", "rocks"), reloj=lambda: reloj["t"])) == "aa:bb:cc:00:00:01"
    assert llamadas["n"] == 1
    reloj["t"] = 1.0    # dentro del TTL (5s por defecto): no debe volver a pedirle la lista a ONOS
    assert asyncio.run(pa.mac_de_ip("10.0.1.5", "http://onos", ("onos", "rocks"), reloj=lambda: reloj["t"])) == "aa:bb:cc:00:00:01"
    assert llamadas["n"] == 1


def test_mac_de_ip_vuelve_a_pedir_la_lista_cuando_vence_el_ttl(monkeypatch):
    pa._hosts_cache.update(t=None, hosts=[])
    llamadas = {"n": 0}

    async def get_falso(self, url, auth=None, timeout=None):
        llamadas["n"] += 1
        return _RespuestaFalsa(200, {"hosts": []})
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", get_falso)

    reloj = {"t": 0.0}
    asyncio.run(pa.mac_de_ip("10.0.1.5", "http://onos", ("onos", "rocks"), reloj=lambda: reloj["t"]))
    reloj["t"] = pa._HOSTS_TTL_S + 1
    asyncio.run(pa.mac_de_ip("10.0.1.5", "http://onos", ("onos", "rocks"), reloj=lambda: reloj["t"]))
    assert llamadas["n"] == 2


def test_mac_de_ip_none_si_onos_no_responde_y_no_rompe_la_cache(monkeypatch):
    pa._hosts_cache.update(t=None, hosts=[])

    async def falla(self, url, auth=None, timeout=None):
        raise pa.httpx.ConnectError("sin red")
    monkeypatch.setattr(pa.httpx.AsyncClient, "get", falla)
    assert asyncio.run(pa.mac_de_ip("10.0.1.5", "http://onos", ("onos", "rocks"), reloj=lambda: 0.0)) is None
