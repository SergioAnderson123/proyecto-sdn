"""Freno de tormentas de broadcast (lectura de ovs-ofctl dump-ports, tasas y umbral)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tasas_puertos as t  # noqa: E402

VOLCADO = """\
 port  1: rx pkts=100, bytes=5000, drop=0, errs=0, frame=0, over=0, crc=0
          tx pkts=50, bytes=3000, drop=0, errs=0, coll=0
 port  2: rx pkts=200, bytes=9000, drop=0, errs=0, frame=0, over=0, crc=0
          tx pkts=10, bytes=600, drop=0, errs=0, coll=0
 port LOCAL: rx pkts=5, bytes=300, drop=0, errs=0, frame=0, over=0, crc=0
          tx pkts=5, bytes=300, drop=0, errs=0, coll=0
"""


def test_leer_puertos_saca_rx_y_tx_de_cada_puerto():
    assert t.leer_puertos(VOLCADO) == {"1": (100, 50), "2": (200, 10), "LOCAL": (5, 5)}


def test_leer_puertos_trata_el_signo_de_pregunta_como_cero():
    volcado = " port  3: rx pkts=?, bytes=0, drop=0, errs=0, frame=0, over=0, crc=0\n          tx pkts=?, bytes=0, drop=0, errs=0, coll=0\n"
    assert t.leer_puertos(volcado) == {"3": (0, 0)}


def test_leer_puertos_vacio_si_no_hay_puertos():
    assert t.leer_puertos("") == {}


def test_tasas_resta_la_lectura_anterior_y_divide_por_los_segundos():
    antes = {"1": (100, 50), "2": (200, 10)}
    despues = {"1": (600, 50), "2": (250, 60)}
    filas = t.tasas(antes, despues, 5)
    # puerto 2 crecio mas en total (50+50=100 en 5s = 20pps) que el 1 (500+0=500 en 5s = 100pps rx, 0 tx)
    assert filas[0][0] == "1" and filas[0][1] == 100.0 and filas[0][2] == 0.0
    assert filas[1][0] == "2" and filas[1][1] == 10.0 and filas[1][2] == 10.0


def test_tasas_nunca_da_pps_negativo_si_el_contador_se_reinicio():
    antes = {"1": (1000, 1000)}
    despues = {"1": (5, 5)}   # el bridge se reinicio: el contador bajo
    filas = t.tasas(antes, despues, 5)
    assert filas == [("1", 0.0, 0.0)]


def test_tasas_sin_lectura_anterior_de_un_puerto_nuevo_no_cuenta_como_trafico():
    filas = t.tasas({}, {"1": (999, 999)}, 5)
    assert filas == [("1", 0.0, 0.0)]


def test_hay_tormenta_necesita_dos_puertos_o_mas_sobre_el_umbral():
    assert t.hay_tormenta([("1", 3000, 0), ("2", 100, 0)], 2000) is False
    assert t.hay_tormenta([("1", 3000, 0), ("2", 0, 2500)], 2000) is True


def test_hay_tormenta_ignora_el_puerto_local():
    assert t.hay_tormenta([("LOCAL", 9999, 9999), ("1", 3000, 0)], 2000) is False


def test_hay_tormenta_cuenta_tx_igual_que_rx():
    assert t.hay_tormenta([("1", 0, 3000), ("2", 0, 2500)], 2000) is True


def test_main_imprime_el_resultado_con_el_umbral_dado(monkeypatch, capsys):
    lecturas = iter([VOLCADO, VOLCADO.replace("rx pkts=200", "rx pkts=10200")])   # el puerto 2 se dispara
    monkeypatch.setattr(t, "_volcar", lambda bridge: next(lecturas))
    monkeypatch.setattr(t.time, "sleep", lambda segundos: None)
    t.main(["tasas_puertos.py", "br0", "5", "500"])
    salida = capsys.readouterr().out
    assert "RESULTADO tormenta=no maximo=2000" in salida   # un solo puerto sobre el umbral: no es tormenta (hace falta 2+)


def test_main_usa_br0_5_2000_por_defecto(monkeypatch, capsys):
    monkeypatch.setattr(t, "_volcar", lambda bridge: VOLCADO)
    monkeypatch.setattr(t.time, "sleep", lambda segundos: None)
    t.main(["tasas_puertos.py"])
    assert "RESULTADO tormenta=no maximo=0" in capsys.readouterr().out
