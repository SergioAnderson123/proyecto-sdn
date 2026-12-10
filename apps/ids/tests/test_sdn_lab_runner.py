import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "herramientas"))
import sdn_lab_runner as runner  # noqa: E402


def test_contar_ocurrencias_lee_el_numero_de_grep_c():
    assert runner.contar_ocurrencias("7\n", "") == 7
    assert runner.contar_ocurrencias("0\n", "") == 0


def test_contar_ocurrencias_vacio_es_cero():
    assert runner.contar_ocurrencias("", "") == 0
    assert runner.contar_ocurrencias("\n", "") == 0


def test_extraer_n_packets_suma_solo_la_prioridad_pedida():
    dump = (
        "cookie=0x0, duration=10.5s, table=0, n_packets=120, n_bytes=1000, priority=42000,ip,nw_src=203.0.113.103 actions=drop\n"
        "cookie=0x0, duration=5.2s, table=0, n_packets=300, n_bytes=2000, priority=42000,ip,nw_src=203.0.113.104 actions=drop\n"
        "cookie=0x0, duration=8.0s, table=60, n_packets=999, n_bytes=5000, priority=300,arp actions=output:1\n"
    )
    assert runner.extraer_n_packets(dump, 42000) == 420


def test_extraer_n_packets_sin_coincidencias_es_cero():
    dump = "cookie=0x0, duration=1s, table=0, n_packets=5, priority=100,ip actions=drop\n"
    assert runner.extraer_n_packets(dump, 42000) == 0


def test_escenarios_tienen_limite_acotado_nunca_flood_sin_cota():
    for nombre, esc in runner.ESCENARIOS.items():
        assert "timeout" in esc["comando_ataque"], f"{nombre}: el comando de ataque debe estar acotado con timeout"
