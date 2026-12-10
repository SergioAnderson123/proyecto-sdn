"""Pruebas unitarias del integrador M09 (apps/ids/integrador/integrador.py).

No necesitan ONOS ni Suricata: la función `onos()` se sustituye por un doble.
Ejecutar:  python -m pytest apps/ids/tests -v
"""
import importlib
import ipaddress
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "integrador"))
os.environ.update({"ONOS_URL": "http://onos.test", "ONOS_USER": "u", "ONOS_PASS": "p",
                   "HOME_NET": "10.0.0.0/24", "LISTA_BLANCA": "10.0.0.99/32,10.0.0.10/32",
                   "CORE_DEVICE": "of:0000000000000001"})
integ = importlib.import_module("integrador")


class Resp:
    def __init__(self, cuerpo=None, codigo=200):
        self._c, self.status_code, self.text = cuerpo or {}, codigo, json.dumps(cuerpo or {})

    def json(self):
        return self._c


class OnosFalso:
    """Doble de ONOS: registra las peticiones y devuelve respuestas configurables."""

    def __init__(self):
        self.llamadas, self.hosts, self.flujos, self.falla = [], [], [], None

    def __call__(self, metodo, ruta, **kw):
        self.llamadas.append((metodo, ruta, kw))
        if self.falla:
            raise self.falla
        if metodo == "GET" and ruta == "/hosts":
            return Resp({"hosts": self.hosts})
        if metodo == "GET" and ruta.startswith("/flows/application"):
            return Resp({"flows": self.flujos})
        if metodo == "POST" and ruta == "/flows":
            dev = kw["json"]["flows"][0]["deviceId"]
            return Resp({"flows": [{"deviceId": dev, "flowId": "777"}]})
        return Resp()


@pytest.fixture(autouse=True)
def sin_suplantaciones_recordadas():
    integ._suplantadas.clear()          # la caché de suplantaciones es global del módulo: cada prueba parte limpia
    yield


@pytest.fixture
def onos(monkeypatch):
    falso = OnosFalso()
    monkeypatch.setattr(integ, "onos", falso)
    return falso


def alerta(src, dst, sev=2, direction="to_server", sid=9000002, firma="LOCAL Port scan SYN"):
    return {"event_type": "alert", "timestamp": "2026-10-30T12:00:00.000000+0000", "src_ip": src, "dest_ip": dst,
            "direction": direction, "alert": {"severity": sev, "signature_id": sid, "signature": firma}}


def estado():
    return {"bloqueadas": {}, "inode": None, "offset": 0}


# ---------- decidir() ----------
@pytest.mark.parametrize("ev,esperado", [
    (alerta("10.0.1.10", "10.0.0.50"), ("10.0.1.10", "core")),            # externo -> interno
    (alerta("10.0.0.21", "10.0.1.50"), ("10.0.0.21", "borde")),           # interno -> externo (C2)
    (alerta("10.0.0.21", "10.0.0.50"), ("10.0.0.21", "borde")),           # interno <-> interno (R3/R4): borde del origen
    (alerta("10.0.0.99", "10.0.0.50"), None),                              # interno <-> interno con origen en lista blanca
    (alerta("10.0.1.10", "10.0.1.11"), None),                              # externo <-> externo
    (alerta("10.0.1.10", "10.0.0.10"), ("10.0.1.10", "core")),            # destino en lista blanca: se bloquea al atacante
    (alerta("10.0.0.99", "10.0.1.50"), None),                              # origen en lista blanca
    (alerta("10.0.0.10", "10.0.1.12", direction="to_client"), ("10.0.1.12", "core")),   # firma sobre la respuesta
    (alerta("10.0.1.12", "10.0.0.10", direction="to_client"), None),      # to_client: el atacante sería el servidor (lista blanca)
])
def test_decidir(ev, esperado):
    assert integ.decidir(ev) == esperado


def test_decidir_intranet_desactivable(monkeypatch):
    monkeypatch.setattr(integ, "INTRANET", False)
    assert integ.decidir(alerta("10.0.0.21", "10.0.0.50")) is None


@pytest.mark.parametrize("src,dst", [("2001:db8::1", "10.0.0.50"), ("10.0.1.10", "fe80::1"), ("", "10.0.0.50"), ("basura", "x")])
def test_decidir_ignora_ipv6_y_datos_invalidos(src, dst):
    assert integ.decidir(alerta(src, dst)) is None


def test_decidir_evento_sin_campos():
    assert integ.decidir({}) is None


# ---------- regla_drop() ----------
def test_regla_drop_contenido():
    r = integ.regla_drop("of:0000000000000001", "10.0.1.10")["flows"][0]
    assert r["priority"] == 42000 and 41000 <= r["priority"] <= 44999      # banda de R5
    assert r["treatment"]["instructions"] == []                             # sin instrucciones = DROP
    assert r["isPermanent"] is False and r["timeout"] == 300
    crit = {c["type"]: c for c in r["selector"]["criteria"]}
    assert crit["ETH_TYPE"]["ethType"] == "0x0800" and crit["IPV4_SRC"]["ip"] == "10.0.1.10/32"
    assert ipaddress.ip_network(crit["IPV4_SRC"]["ip"])


# ---------- procesar() ----------
def test_procesa_ataque_externo_en_core(onos):
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)
    assert "10.0.1.10" in st["bloqueadas"]
    v = st["bloqueadas"]["10.0.1.10"]
    assert v["device"] == "of:0000000000000001" and v["flow_id"] == "777" and v["sid"] == 9000002
    assert v["t_post"] <= v["t_201"] and v["vence"] > time.time()
    post = [c for c in onos.llamadas if c[0] == "POST"]
    assert len(post) == 1 and post[0][2]["params"]["appId"] == integ.APP_ID


def test_ignora_severidad_alta(onos):
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50", sev=3), st)
    assert st["bloqueadas"] == {} and onos.llamadas == []


def test_ignora_eventos_que_no_son_alertas(onos):
    st = estado()
    integ.procesar({"event_type": "flow", "src_ip": "10.0.1.10", "dest_ip": "10.0.0.50"}, st)
    assert st["bloqueadas"] == {} and onos.llamadas == []


def test_deduplica_misma_ip(onos):
    st = estado()
    for _ in range(50):                      # un escaneo genera decenas de alertas
        integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)
    assert len([c for c in onos.llamadas if c[0] == "POST"]) == 1


def test_host_interno_se_bloquea_en_su_borde(onos):
    onos.hosts = [{"ipAddresses": ["10.0.0.21"], "locations": [{"elementId": "of:0000000000000003", "port": "1"}]}]
    st = estado()
    integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)
    assert st["bloqueadas"]["10.0.0.21"]["device"] == "of:0000000000000003"


def test_host_interno_desconocido_cae_al_core(onos):
    st = estado()
    integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)      # ONOS no lo conoce
    assert st["bloqueadas"]["10.0.0.21"]["device"] == integ.CORE_DEVICE


def test_error_permanente_descarta_sin_bloquear(monkeypatch):
    def rechaza(*a, **k):
        raise integ.Descartar("HTTP 400")
    monkeypatch.setattr(integ, "onos", rechaza)
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)       # no debe propagar la excepción
    assert st["bloqueadas"] == {}


def test_error_transitorio_se_propaga_y_no_registra(onos):
    onos.falla = integ.Reintentar("HTTP 503")
    st = estado()
    with pytest.raises(integ.Reintentar):
        integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)
    assert st["bloqueadas"] == {}                              # la alerta se reintentará


# ---------- onos(): clasificación de errores HTTP ----------
@pytest.mark.parametrize("codigo,excepcion", [(500, "Reintentar"), (503, "Reintentar"), (401, "Reintentar"), (403, "Reintentar"),
                                              (408, "Reintentar"), (429, "Reintentar"), (400, "Descartar"), (404, "Descartar")])
def test_clasificacion_http(monkeypatch, codigo, excepcion):
    monkeypatch.setattr(integ.requests, "request", lambda *a, **k: Resp({}, codigo))
    with pytest.raises(getattr(integ, excepcion)):
        integ.onos("GET", "/x")


def test_red_caida_es_reintentable(monkeypatch):
    def cae(*a, **k):
        raise integ.requests.ConnectionError("sin red")
    monkeypatch.setattr(integ.requests, "request", cae)
    with pytest.raises(integ.Reintentar):
        integ.onos("GET", "/x")


def test_exito_devuelve_respuesta(monkeypatch):
    monkeypatch.setattr(integ.requests, "request", lambda *a, **k: Resp({"ok": 1}, 201))
    assert integ.onos("POST", "/flows").status_code == 201


# ---------- reconciliar() ----------
def flujo_onos(ip):
    return {"selector": {"criteria": [{"type": "ETH_TYPE"}, {"type": "IPV4_SRC", "ip": f"{ip}/32"}]}}


def bloqueada(ip, hace=60):
    return {"vence": time.time() + 200, "t_201": time.time() - hace}


def test_reconcilia_olvida_ip_sin_flujo(onos):
    onos.flujos = [flujo_onos("10.0.1.11")]
    st = estado()
    st["bloqueadas"] = {"10.0.1.10": bloqueada("10.0.1.10"), "10.0.1.11": bloqueada("10.0.1.11")}
    integ.reconciliar(st)
    assert set(st["bloqueadas"]) == {"10.0.1.11"}


def test_reconcilia_respeta_periodo_de_gracia(onos):
    onos.flujos = []                                           # ONOS aún no refleja el flujo recién creado
    st = estado()
    st["bloqueadas"] = {"10.0.1.10": bloqueada("10.0.1.10", hace=1)}
    integ.reconciliar(st)
    assert "10.0.1.10" in st["bloqueadas"]


def test_reconcilia_sin_bloqueos_no_consulta(onos):
    integ.reconciliar(estado())
    assert onos.llamadas == []


def test_reconcilia_si_onos_falla_conserva_lista(onos):
    onos.falla = integ.Reintentar("HTTP 503")
    st = estado()
    st["bloqueadas"] = {"10.0.1.10": bloqueada("10.0.1.10")}
    with pytest.raises(integ.Reintentar):
        integ.reconciliar(st)
    assert "10.0.1.10" in st["bloqueadas"]


# ---------- estado en disco ----------
def test_estado_ida_y_vuelta(tmp_path, monkeypatch):
    monkeypatch.setattr(integ, "STATE_PATH", str(tmp_path / "sub" / "state.json"))
    st = estado()
    st.update(inode=123, offset=4567)
    st["bloqueadas"]["10.0.1.10"] = {"vence": 1.0}
    integ.guardar_estado(st)
    assert integ.cargar_estado() == st


def test_estado_inexistente_o_corrupto(tmp_path, monkeypatch):
    monkeypatch.setattr(integ, "STATE_PATH", str(tmp_path / "no_existe.json"))
    assert integ.cargar_estado() == {"bloqueadas": {}, "inode": None, "offset": 0}
    corrupto = tmp_path / "malo.json"
    corrupto.write_text("{no es json")
    monkeypatch.setattr(integ, "STATE_PATH", str(corrupto))
    assert integ.cargar_estado()["bloqueadas"] == {}


def test_estado_migra_formato_anterior(tmp_path, monkeypatch):
    viejo = tmp_path / "viejo.json"
    viejo.write_text(json.dumps({"bloqueadas": {"10.0.1.10": 1793404063.6}, "inode": 5, "offset": 9}))
    monkeypatch.setattr(integ, "STATE_PATH", str(viejo))
    assert integ.cargar_estado()["bloqueadas"]["10.0.1.10"] == {"vence": 1793404063.6}


def test_guardado_atomico_no_deja_temporales(tmp_path, monkeypatch):
    monkeypatch.setattr(integ, "STATE_PATH", str(tmp_path / "state.json"))
    integ.guardar_estado(estado())
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json"]


# ---------- I11: revocar la sesión de R1/R2 al bloquear un host interno ----------
class PostFalso:
    def __init__(self, estado="revocada", codigo=200, falla=None):
        self.llamadas, self.estado, self.codigo, self.falla = [], estado, codigo, falla

    def __call__(self, url, json=None, timeout=None, **kw):
        self.llamadas.append((url, json))
        if self.falla:
            raise self.falla
        return Resp({"status": self.estado}, self.codigo)


@pytest.fixture
def mapper(monkeypatch):
    monkeypatch.setattr(integ, "MAPPER_URL", "http://mapper.test:5000")
    falso = PostFalso()
    monkeypatch.setattr(integ.requests, "post", falso)
    return falso


HOST_INTERNO = [{"ipAddresses": ["10.0.0.21"], "mac": "00:00:00:00:00:AB", "locations": [{"elementId": "of:0000000000000003", "port": "1"}]}]


def test_i11_desactivada_sin_mapper_url(onos, monkeypatch):
    monkeypatch.setattr(integ, "MAPPER_URL", "")
    assert integ.revocar_sesion("10.0.0.21") is None
    assert onos.llamadas == []


def test_i11_pide_al_mapper_revocar_con_la_mac_de_onos(onos, mapper):
    onos.hosts = HOST_INTERNO
    assert integ.revocar_sesion("10.0.0.21") == "revocada"
    url, cuerpo = mapper.llamadas[0]
    assert url == "http://mapper.test:5000/sessions/revoke"
    assert cuerpo == {"mac": "00:00:00:00:00:ab", "motivo": "R5", "segundos": integ.BLOCK_SEC}


def test_i11_sin_mac_en_onos_no_llama_al_mapper(onos, mapper):
    assert integ.revocar_sesion("10.0.0.21") is None
    assert mapper.llamadas == []


@pytest.mark.parametrize("falla", [integ.requests.ConnectionError("caído"), integ.requests.Timeout("lento")])
def test_i11_un_mapper_caido_no_rompe_el_bloqueo(onos, monkeypatch, falla):
    monkeypatch.setattr(integ, "MAPPER_URL", "http://mapper.test:5000")
    monkeypatch.setattr(integ.requests, "post", PostFalso(falla=falla))
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)           # no lanza
    assert "10.0.0.21" in st["bloqueadas"] and st["bloqueadas"]["10.0.0.21"]["sesion"] is None


def test_i11_host_interno_bloqueado_queda_con_su_sesion_revocada(onos, mapper):
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)
    assert st["bloqueadas"]["10.0.0.21"]["sesion"] == "revocada"
    assert len(mapper.llamadas) == 1


def test_i11_atacante_externo_no_toca_sesiones(onos, mapper):
    st = estado()
    integ.procesar(alerta("10.0.1.11", "10.0.0.10"), st)             # externo -> Core: no hay sesión R1/R2 que revocar
    assert "sesion" not in st["bloqueadas"]["10.0.1.11"] and mapper.llamadas == []


# ---------- I11: la MAC sale de la alerta de Suricata (ether) antes que de ONOS ----------
def con_ether(ev, src_mac, dest_mac):
    ev = dict(ev)
    ev["ether"] = {"src_mac": src_mac, "dest_mac": dest_mac}
    return ev


def test_mac_del_evento_toma_la_mac_origen_si_el_atacante_es_el_origen():
    ev = con_ether(alerta("10.0.0.21", "10.0.1.50"), "AA:BB:CC:00:00:01", "AA:BB:CC:00:00:02")
    assert integ.mac_del_evento(ev, "10.0.0.21") == "aa:bb:cc:00:00:01"


def test_mac_del_evento_toma_la_mac_destino_si_el_evento_esta_invertido():
    ev = con_ether(alerta("10.0.0.10", "10.0.0.21", direction="to_client"), "AA:BB:CC:00:00:01", "AA:BB:CC:00:00:02")
    assert integ.mac_del_evento(ev, "10.0.0.21") == "aa:bb:cc:00:00:02"


def test_mac_del_evento_sin_ether_es_none():
    assert integ.mac_del_evento(alerta("10.0.0.21", "10.0.1.50"), "10.0.0.21") is None


def test_i11_usa_la_mac_de_la_alerta_sin_consultar_a_onos(onos, mapper):
    ev = con_ether(alerta("10.0.0.21", "10.0.1.50"), "00:00:00:00:00:AB", "00:00:00:00:00:CD")
    st = estado()
    integ.procesar(ev, st)
    assert st["bloqueadas"]["10.0.0.21"]["sesion"] == "revocada"
    assert mapper.llamadas[0][1]["mac"] == "00:00:00:00:00:ab"


# ---------- Anti-suplantación: la MAC de la alerta debe coincidir con la que ONOS conoce para esa IP ----------
MAC_REAL = "00:00:00:00:00:AB"           # la de HOST_INTERNO en ONOS
MAC_ATACANTE = "de:ad:be:ef:00:01"


def test_suplantacion_no_bloquea_ni_revoca_al_dueno_legitimo(onos, mapper):
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_ATACANTE, "00:00:00:00:00:cd"), st)
    assert st["bloqueadas"] == {}
    assert [c for c in onos.llamadas if c[0] == "POST"] == [] and mapper.llamadas == []


def test_origen_legitimo_con_su_misma_mac_se_bloquea(onos, mapper):
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_REAL, "00:00:00:00:00:cd"), st)
    assert "10.0.0.21" in st["bloqueadas"] and st["bloqueadas"]["10.0.0.21"]["sesion"] == "revocada"


def test_sin_mac_en_la_alerta_no_se_puede_verificar_y_se_bloquea(onos):
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)           # eve-log sin ethernet
    assert "10.0.0.21" in st["bloqueadas"]


def test_host_desconocido_para_onos_no_se_puede_verificar_y_se_bloquea(onos):
    st = estado()
    integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_ATACANTE, "00:00:00:00:00:cd"), st)
    assert "10.0.0.21" in st["bloqueadas"]


def test_mac_de_gateway_se_acepta_porque_es_trafico_enrutado(onos, monkeypatch):
    monkeypatch.setattr(integ, "MACS_GATEWAY", {MAC_ATACANTE})
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_ATACANTE.upper(), "00:00:00:00:00:cd"), st)
    assert "10.0.0.21" in st["bloqueadas"]


def test_verificacion_desactivable(onos, monkeypatch):
    monkeypatch.setattr(integ, "VERIFICAR_ORIGEN", False)
    onos.hosts = HOST_INTERNO
    st = estado()
    integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_ATACANTE, "00:00:00:00:00:cd"), st)
    assert "10.0.0.21" in st["bloqueadas"]


def test_inundacion_suplantada_consulta_a_onos_una_sola_vez(onos):
    onos.hosts = HOST_INTERNO
    ev = con_ether(alerta("10.0.0.21", "10.0.1.50"), "de:ad:be:ef:00:02", "00:00:00:00:00:cd")
    st = estado()
    for _ in range(100):
        integ.procesar(ev, st)
    assert len([c for c in onos.llamadas if c[1] == "/hosts"]) == 1 and st["bloqueadas"] == {}


def test_atacante_externo_no_pasa_por_la_verificacion(onos):
    st = estado()
    integ.procesar(con_ether(alerta("10.0.1.10", "10.0.0.50"), MAC_ATACANTE, "00:00:00:00:00:cd"), st)
    assert "10.0.1.10" in st["bloqueadas"] and [c for c in onos.llamadas if c[1] == "/hosts"] == []


def test_onos_caido_al_verificar_se_reintenta_y_no_se_pierde_la_alerta(onos):
    onos.falla = integ.Reintentar("ONOS caído")
    with pytest.raises(integ.Reintentar):
        integ.procesar(con_ether(alerta("10.0.0.21", "10.0.1.50"), MAC_ATACANTE, "00:00:00:00:00:cd"), estado())


# ---------- I11: autenticación con el Policy Mapper (X-R5-Token) ----------
class PostConCabeceras(PostFalso):
    def __call__(self, url, json=None, timeout=None, headers=None, **kw):
        self.cabeceras = headers
        return super().__call__(url, json=json, timeout=timeout, **kw)


def test_i11_envia_la_clave_de_r5_en_la_cabecera(onos, monkeypatch):
    falso = PostConCabeceras()
    monkeypatch.setattr(integ, "MAPPER_URL", "http://mapper.test:5000")
    monkeypatch.setattr(integ, "R5_TOKEN", "clave-r5")
    monkeypatch.setattr(integ.requests, "post", falso)
    onos.hosts = HOST_INTERNO
    assert integ.revocar_sesion("10.0.0.21") == "revocada"
    assert falso.cabeceras == {"X-R5-Token": "clave-r5"}


def test_i11_clave_rechazada_no_rompe_el_bloqueo_y_avisa(onos, monkeypatch, caplog):
    falso = PostConCabeceras(estado=None, codigo=403)
    monkeypatch.setattr(integ, "MAPPER_URL", "http://mapper.test:5000")
    monkeypatch.setattr(integ.requests, "post", falso)
    onos.hosts = HOST_INTERNO
    st = estado()
    with caplog.at_level("WARNING"):
        integ.procesar(alerta("10.0.0.21", "10.0.1.50"), st)
    assert "10.0.0.21" in st["bloqueadas"] and st["bloqueadas"]["10.0.0.21"]["sesion"] is None
    assert "R5_TOKEN" in caplog.text


# ---------- C9: lista negra de destinos (decidir_destino / procesar) ----------
def alerta_destino(src, dst, sid=9000053, direction="to_server"):
    return alerta(src, dst, sid=sid, firma="LOCAL Destino en lista negra de IPs maliciosas (C9)", direction=direction)


def test_decidir_destino_sin_lista_configurada_no_hace_nada(monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [])
    a = integ.normalizar_alerta(alerta_destino("10.0.0.21", "203.0.113.60"))
    assert integ.decidir_destino(a) is None


def test_decidir_destino_sid_ajeno_no_hace_nada(monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    a = integ.normalizar_alerta(alerta("10.0.0.21", "203.0.113.60", sid=9000002))   # otro sid, no de blacklist
    assert integ.decidir_destino(a) is None


def test_decidir_destino_encuentra_la_ip_en_el_destino(monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    a = integ.normalizar_alerta(alerta_destino("10.0.0.21", "203.0.113.60"))
    assert integ.decidir_destino(a) == "203.0.113.60"


def test_decidir_destino_encuentra_la_ip_en_el_origen(monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    a = integ.normalizar_alerta(alerta_destino("203.0.113.60", "10.0.0.21", sid=9000054))
    assert integ.decidir_destino(a) == "203.0.113.60"


def test_procesar_bloquea_por_destino_con_ipv4_dst(onos, monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    st = estado()
    integ.procesar(alerta_destino("10.0.0.21", "203.0.113.60"), st)
    assert "dst:203.0.113.60" in st["bloqueadas"]
    assert "203.0.113.60" not in st["bloqueadas"]           # no se confunde con un bloqueo por origen
    post = [c for c in onos.llamadas if c[0] == "POST"]
    assert len(post) == 1
    criterios = post[0][2]["json"]["flows"][0]["selector"]["criteria"]
    assert {"type": "IPV4_DST", "ip": "203.0.113.60/32"} in criterios


def test_procesar_destino_es_idempotente(onos, monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    st = estado()
    for _ in range(5):
        integ.procesar(alerta_destino("10.0.0.21", "203.0.113.60"), st)
    assert len([c for c in onos.llamadas if c[0] == "POST"]) == 1


def test_reconciliar_no_confunde_bloqueo_por_destino_con_por_origen(onos, monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    st = estado()
    integ.procesar(alerta_destino("10.0.0.21", "203.0.113.60"), st)
    onos.flujos = [{"selector": {"criteria": [{"type": "IPV4_DST", "ip": "203.0.113.60/32"}]}}]
    integ.reconciliar(st)
    assert "dst:203.0.113.60" in st["bloqueadas"]            # el flujo IPV4_DST sigue existiendo: no se libera

    onos.flujos = []
    st["bloqueadas"]["dst:203.0.113.60"]["t_201"] = time.time() - integ.GRACIA_SEC - 1
    integ.reconciliar(st)
    assert "dst:203.0.113.60" not in st["bloqueadas"]


# ---------- MAX_BLOQUEOS: presupuesto de TCAM ----------
def test_tcam_lleno_sin_limite_nunca_bloquea_mas(monkeypatch):
    monkeypatch.setattr(integ, "MAX_BLOQUEOS", 0)
    st = {"bloqueadas": {str(i): {} for i in range(1000)}}
    assert integ.tcam_lleno(st) is False


def test_tcam_lleno_con_limite(monkeypatch):
    monkeypatch.setattr(integ, "MAX_BLOQUEOS", 2)
    assert integ.tcam_lleno({"bloqueadas": {"a": {}}}) is False
    assert integ.tcam_lleno({"bloqueadas": {"a": {}, "b": {}}}) is True


def test_procesar_rechaza_nuevo_bloqueo_si_la_tcam_esta_llena(onos, monkeypatch, caplog):
    monkeypatch.setattr(integ, "MAX_BLOQUEOS", 1)
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)                 # ocupa el único cupo
    with caplog.at_level("WARNING"):
        integ.procesar(alerta("10.0.1.11", "10.0.0.50"), st)             # otro atacante: ya no hay cupo
    assert "10.0.1.10" in st["bloqueadas"] and "10.0.1.11" not in st["bloqueadas"]
    assert len([c for c in onos.llamadas if c[0] == "POST"]) == 1
    assert "TCAM" in caplog.text


def test_procesar_no_desaloja_un_bloqueo_existente_al_llenarse(onos, monkeypatch):
    monkeypatch.setattr(integ, "MAX_BLOQUEOS", 1)
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)
    integ.procesar(alerta("10.0.1.11", "10.0.0.50"), st)
    assert st["bloqueadas"]["10.0.1.10"]["vence"] > 0                    # el primero sigue intacto


def test_tcam_llena_tambien_bloquea_el_rechazo_de_c9(onos, monkeypatch):
    monkeypatch.setattr(integ, "BLACKLIST_DESTINOS", [ipaddress.ip_network("203.0.113.60/32")])
    monkeypatch.setattr(integ, "MAX_BLOQUEOS", 1)
    st = estado()
    integ.procesar(alerta("10.0.1.10", "10.0.0.50"), st)                 # ocupa el único cupo
    integ.procesar(alerta_destino("10.0.0.21", "203.0.113.60"), st)
    assert "dst:203.0.113.60" not in st["bloqueadas"]
    assert len([c for c in onos.llamadas if c[0] == "POST"]) == 1
