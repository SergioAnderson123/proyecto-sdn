import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "herramientas"))
import detectar_arp_spoofing as dap  # noqa: E402


def test_ip_vista_por_primera_vez_no_dispara():
    estado = {}
    eventos = dap.detectar_cambios(estado, {"10.0.1.10": "aa:aa"}, ahora=100.0, estable_sec=5)
    assert eventos == []
    assert estado == {"10.0.1.10": {"mac": "aa:aa", "desde": 100.0}}


def test_misma_mac_no_dispara():
    estado = {"10.0.1.10": {"mac": "aa:aa", "desde": 0.0}}
    eventos = dap.detectar_cambios(estado, {"10.0.1.10": "aa:aa"}, ahora=100.0, estable_sec=5)
    assert eventos == []


def test_cambio_de_mac_antes_de_estable_no_dispara_pero_actualiza_la_referencia():
    estado = {"10.0.1.10": {"mac": "aa:aa", "desde": 99.0}}       # llevaba 1s, no >= estable_sec=5
    eventos = dap.detectar_cambios(estado, {"10.0.1.10": "bb:bb"}, ahora=100.0, estable_sec=5)
    assert eventos == []
    assert estado["10.0.1.10"] == {"mac": "bb:bb", "desde": 100.0}


def test_cambio_de_mac_estable_dispara_y_resuelve_al_atacante():
    estado = {"10.0.1.10": {"mac": "aa:aa", "desde": 0.0}}        # llevaba 100s, >= estable_sec=5
    actuales = {"10.0.1.10": "bb:bb", "10.0.1.99": "bb:bb"}       # bb:bb tambien es dueño de 10.0.1.99
    eventos = dap.detectar_cambios(estado, actuales, ahora=100.0, estable_sec=5)
    assert eventos == [("10.0.1.10", "bb:bb", "10.0.1.99")]
    assert estado["10.0.1.10"] == {"mac": "bb:bb", "desde": 100.0}    # no se re-dispara en el siguiente sondeo


def test_cambio_de_mac_estable_sin_otra_ip_conocida_dispara_con_atacante_none():
    estado = {"10.0.1.10": {"mac": "aa:aa", "desde": 0.0}}
    eventos = dap.detectar_cambios(estado, {"10.0.1.10": "bb:bb"}, ahora=100.0, estable_sec=5)
    assert eventos == [("10.0.1.10", "bb:bb", None)]


def test_ip_propia_ignora_la_ip_excluida():
    bindings = {"10.0.1.10": "bb:bb", "10.0.1.99": "bb:bb", "10.0.1.5": "cc:cc"}
    assert dap.ip_propia("bb:bb", bindings, ip_excluida="10.0.1.10") == "10.0.1.99"
    assert dap.ip_propia("cc:cc", bindings, ip_excluida="10.0.1.5") is None


def test_alerta_json_trae_los_campos_que_exige_normalizar_alerta():
    linea = dap.alerta_json("10.0.1.10", "bb:bb:bb:bb:bb:bb", "10.0.1.99")
    ev = json.loads(linea)
    assert ev["event_type"] == "alert"
    assert ev["src_ip"] == "10.0.1.99" and ev["dest_ip"] == "10.0.1.10"
    assert ev["alert"]["severity"] == 1 and ev["alert"]["signature_id"] == dap.SID
    assert ev["ether"]["src_mac"] == "bb:bb:bb:bb:bb:bb"


def test_parsear_confiables_arma_el_diccionario_ip_mac():
    assert dap.parsear_confiables("10.0.1.254=02:00:5E:00:00:FE, 10.0.2.254=02:00:5e:00:00:fe") == {
        "10.0.1.254": "02:00:5e:00:00:fe",
        "10.0.2.254": "02:00:5e:00:00:fe",
    }


def test_parsear_confiables_ignora_entradas_invalidas():
    assert dap.parsear_confiables("no-es-un-par,  ,256.0.0.1=aa:aa,10.0.1.254=02:00:5e:00:00:fe") == {
        "10.0.1.254": "02:00:5e:00:00:fe",
    }


def test_parsear_confiables_vacio_no_rompe():
    assert dap.parsear_confiables("") == {}
    assert dap.parsear_confiables(None) == {}


def test_gateway_sembrado_detecta_suplantacion_desde_el_primer_sondeo():
    # Simula lo que hace vigilar(): sembrar `estado` con una confiable antes del primer sondeo.
    estado = {"10.0.1.254": {"mac": "02:00:5e:00:00:fe", "desde": 0.0}}
    actuales = {"10.0.1.254": "aa:bb:cc:dd:ee:ff", "10.0.1.100": "aa:bb:cc:dd:ee:ff"}  # h1-profesor suplanta al gateway
    eventos = dap.detectar_cambios(estado, actuales, ahora=1000.0, estable_sec=5)
    assert eventos == [("10.0.1.254", "aa:bb:cc:dd:ee:ff", "10.0.1.100")]


def test_no_se_bloquea_nunca_a_la_victima_cuando_no_hay_atacante_resuelto():
    # Semantica de contrato: si ip_atacante es None, el llamador (vigilar()) no debe inyectar ninguna alerta.
    # Lo verificamos indirectamente: alerta_json con ip_atacante=None pondria src_ip=None, que normalizar_alerta()
    # del integrador rechaza (no es una IPv4 valida) -- nunca resolveria en un bloqueo a la IP de la victima.
    linea = dap.alerta_json("10.0.1.10", "bb:bb", None)
    ev = json.loads(linea)
    assert ev["src_ip"] is None
