"""Pruebas de pruebas/comparar_estrategias_drop.py: confirma, de forma reproducible y sin red, lo que de verdad
cambia entre bloquear solo en el borde y en los 3 switches (y lo que NO cambia, que suele asumirse mal)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "herramientas"))
import comparar_estrategias_drop as c  # noqa: E402


@pytest.fixture(autouse=True)
def restaurar_integrador():
    """El script sustituye onos y CORE_DEVICES del integrador: se restauran para no afectar a las demas pruebas."""
    antes = (c.integ.onos, c.integ.CORE_DEVICES, c.integ.CORE_DEVICE)
    yield
    c.integ.onos, c.integ.CORE_DEVICES, c.integ.CORE_DEVICE = antes


def test_solo_borde_bloquea_a_los_k_atacantes_con_una_regla_cada_uno():
    r = c.correr_estrategia("solo-borde", [c.BORDE], k=5)
    assert r["posts_onos"] == 5 and r["reglas_tcam"] == 5 and r["reglas_por_atacante"] == 1.0


def test_tres_switches_bloquea_a_los_k_atacantes_con_tres_reglas_cada_uno():
    r = c.correr_estrategia("3-switches", [c.BORDE, c.CORE1, c.CORE2], k=5)
    assert r["posts_onos"] == 5 and r["reglas_tcam"] == 15 and r["reglas_por_atacante"] == 3.0


def test_el_numero_de_post_a_onos_no_cambia_con_la_cantidad_de_switches():
    """Lo que suele asumirse mal: mas switches no significa mas peticiones a ONOS. aplicar() arma todos los
    flujos de un atacante en una sola peticion, con tantos dispositivos como haga falta."""
    borde = c.correr_estrategia("solo-borde", [c.BORDE], k=10)
    tres = c.correr_estrategia("3-switches", [c.BORDE, c.CORE1, c.CORE2], k=10)
    assert borde["posts_onos"] == tres["posts_onos"] == 10


def test_el_costo_en_tcam_crece_con_el_numero_de_switches():
    borde = c.correr_estrategia("solo-borde", [c.BORDE], k=10)
    tres = c.correr_estrategia("3-switches", [c.BORDE, c.CORE1, c.CORE2], k=10)
    assert tres["reglas_tcam"] == 3 * borde["reglas_tcam"]
