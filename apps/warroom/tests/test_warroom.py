"""Pruebas del War Room que no necesitan VM, red ni navegador: inventario, validacion del destino, catalogo de
ataques, datos mock y la validacion del lanzador. Para el lanzador se fuerza MOCK_MODE antes de importar server."""
import os
import sys

os.environ["MOCK_MODE"] = "1"      # debe ir ANTES de importar server (lee MOCK al importarse)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import attacks        # noqa: E402
import inventory      # noqa: E402
import mock_data      # noqa: E402


# ---------- inventario y validacion de destino ----------
def test_inventario_ejemplo_tiene_las_14_vms():
    inv = inventory.cargar_inventario(inventory.EJEMPLO)
    assert len(inv["vms"]) == 14
    for n in ["node-ctrl-1", "node-sec-1", "switch-borde", "sw-core-1", "vm-atacante", "h1-profesor", "h2-alumno", "server"]:
        assert n in inv["vms"]


def test_destino_permitido_solo_acepta_redes_del_laboratorio():
    inv = inventory.cargar_inventario(inventory.EJEMPLO)
    assert inventory.destino_permitido(inv, "10.0.0.10")       # red del campus: si
    assert inventory.destino_permitido(inv, "203.0.113.50")    # red externa del lab: si
    assert not inventory.destino_permitido(inv, "8.8.8.8")     # fuera del lab: NO
    assert not inventory.destino_permitido(inv, "no-es-ip")


def test_hosts_atacantes_son_los_tres_hosts():
    inv = inventory.cargar_inventario(inventory.EJEMPLO)
    assert set(inventory.hosts_atacantes(inv)) == {"vm-atacante", "h1-profesor", "h2-alumno"}


def test_grafo_no_tiene_enlaces_a_nodos_inexistentes():
    ids = {n["id"] for n in inventory.TOPOLOGIA["nodos"]}
    for e in inventory.TOPOLOGIA["enlaces"]:
        assert e["de"] in ids and e["a"] in ids


# ---------- catalogo de ataques ----------
def test_catalogo_lista_los_perfiles_sin_las_funciones():
    cat = attacks.catalogo()
    claves = {c["clave"] for c in cat}
    assert claves == {"nmap", "syn", "sqlmap", "icmp"}
    assert all("construir" not in c for c in cat)      # no se serializan funciones al navegador


def test_comando_mete_el_destino_y_nunca_usa_flood_sin_limite():
    for clave in attacks.PERFILES:
        cmd = attacks.comando(clave, "10.0.0.10")
        assert "10.0.0.10" in cmd
        # todos los perfiles son acotados: o no usan --flood, o lo usan con un timeout que hace de respaldo del boton STOP
        assert "--flood" not in cmd or "timeout" in cmd


def test_patron_sirve_para_pkill():
    assert attacks.patron("nmap") == "nmap"
    assert attacks.patron("syn") == "hping3"


# ---------- datos mock ----------
def test_mock_sin_ataque_no_tiene_drops_y_todo_up():
    est = mock_data.EstadoMock()
    est.tick()
    assert est.tabla_drops() == []
    assert all(v == "UP" for v in est.estado_nodos().values())


def test_mock_con_ataque_genera_drops_crecientes_y_pone_en_alerta():
    est = mock_data.EstadoMock()
    est.iniciar_ataque("vm-atacante", "nmap", "10.0.0.10", "203.0.113.103")
    est.tick()
    p1 = est.tabla_drops()[0]["paquetes"] if est.tabla_drops() else None
    est.tick()
    drops = est.tabla_drops()
    assert drops and any(d["switch"] == "switch-borde" for d in drops)
    assert est.estado_nodos()["server"] == "ALERT"
    # el contador del borde crece de un tick al otro
    borde = [d for d in drops if d["switch"] == "switch-borde"][0]
    assert borde["paquetes"] >= (p1 or 0)


def test_mock_salida_de_ataque_termina_y_empieza_por_el_comando():
    lineas = list(mock_data.salida_de_ataque("nmap", "10.0.0.10", "203.0.113.103"))
    assert lineas[0].startswith("$ ")
    assert "fin del ataque simulado" in lineas[-1]


# ---------- validacion del lanzador (server, en MOCK_MODE) ----------
def test_lanzar_rechaza_perfil_origen_y_destino_invalidos():
    import server
    assert server.lanzar_ataque("vm-atacante", "inexistente", "10.0.0.10")[0] is False
    assert server.lanzar_ataque("server", "nmap", "10.0.0.10")[0] is False        # server no es un host atacante
    assert server.lanzar_ataque("vm-atacante", "nmap", "8.8.8.8")[0] is False        # destino fuera del lab


def test_lanzar_y_detener_un_ataque_mock():
    import server
    ok, _ = server.lanzar_ataque("h1-profesor", "nmap", "10.0.0.10")
    assert ok and "h1-profesor" in server._ataques
    ok2, _ = server.detener_ataque("h1-profesor")
    assert ok2
