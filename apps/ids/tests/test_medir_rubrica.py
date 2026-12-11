"""Pruebas de medir_rubrica.py sin laboratorio: lectura de salidas, resumenes y comandos acotados."""
import ipaddress
import os
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "herramientas"))
import medir_rubrica as m  # noqa: E402


def test_lee_hping_y_curl():
    assert m.hping_stats("1838 packets transmitted, 202 packets received, 90% packet loss") == (1838, 202)
    assert m.hping_stats("nada") is None
    assert m.parsear_curl("200 0.001 0.004\n000 0.0 3.0\nruido") == [(200, 1.0, 4.0), (0, 0.0, 3000.0)]


def test_resumen_r4_cuenta_deteccion_y_origen():
    corridas = [{"esperadas": ["10.0.2.100"], "bloqueadas": ["10.0.2.100"], "deteccion_ms": 500.0, "mitigacion_ms": 30.0, "paso_pct": 11.0},
                {"esperadas": ["10.0.2.100"], "bloqueadas": [], "deteccion_ms": None, "mitigacion_ms": None, "paso_pct": None}]
    r = m.resumir_r4(corridas)
    assert (r["n"], r["detectadas"], r["origen_correcto"]) == (2, 1, (1, 1))
    assert r["mitigacion_ms"]["media"] == 30.0 and m.resumen([]) is None


def test_los_ataques_tienen_tope_y_los_fragmentos_python_compilan():
    for desc, pasos, origenes in m.ESCENARIOS.values():
        for vm, cmd in pasos:
            assert vm in origenes and "--flood" not in cmd
            assert "timeout" in cmd or "range(150)" in cmd
            t = shlex.split(cmd)
            if "-c" in t and "python3" in t:
                compile(t[t.index("-c") + 1], desc, "exec")


def test_las_reglas_de_escala_no_tocan_trafico_real():
    reglas = m.reglas_de_prueba(500, "of:1")
    ips = {c["ip"] for r in reglas for c in r["selector"]["criteria"] if c["type"] == "IPV4_SRC"}
    assert len(ips) == 500
    assert all(ipaddress.ip_network(i).subnet_of(ipaddress.ip_network("198.18.0.0/15")) for i in ips)


def test_dry_run_de_cada_subcomando():
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "herramientas", "medir_rubrica.py")
    for sub in ("r4", "legitimo", "latencia", "reglas"):
        p = subprocess.run([sys.executable, script, sub, "--dry-run"], capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        assert "[simulado]" in p.stdout
