"""Inventario y grafo de la topologia del War Room (las 14 VM del slice VNRT del Grupo 4).

Dos cosas:
  1. cargar_inventario(): lee config/inventory.json (IP de gestion, SSH, ONOS, exporters, redes). En MOCK_MODE no
     hace falta: devuelve el ejemplo si no existe el real.
  2. TOPOLOGIA: el grafo fijo (nodos con su posicion en el lienzo y los enlaces), calcado del diagrama oficial. Se
     usa para dibujar el mapa; el ESTADO en vivo (UP/DOWN/ALERT) se calcula aparte (telemetry.py o mock_data.py) y
     se cruza con este grafo por el id del nodo.

Sin dependencias: json de la biblioteca estandar (el inventario es JSON justamente para no exigir PyYAML en la laptop).
"""
import ipaddress
import json
import os

AQUI = os.path.dirname(os.path.abspath(__file__))
INVENTARIO = os.path.join(AQUI, "config", "inventory.json")
SLICE14 = os.path.join(AQUI, "config", "inventory.slice14.json")
EJEMPLO = os.path.join(AQUI, "config", "inventory.example.json")


def cargar_inventario(ruta=None):
    """Devuelve el inventario como dict. Orden de preferencia: config/inventory.json (el tuyo, si lo creas) ->
    config/inventory.slice14.json (el del slice real, versionado) -> config/inventory.example.json. Asi, en switch-borde,
    un `git pull` deja el modo real listo sin copiar nada; y MOCK_MODE funciona con cualquiera de los tres."""
    if ruta is None:
        ruta = next((p for p in (INVENTARIO, SLICE14, EJEMPLO) if os.path.exists(p)), EJEMPLO)
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def destino_permitido(inv, ip):
    """True si `ip` cae dentro de las redes de laboratorio declaradas. El lanzador de ataques lo exige: la
    herramienta nunca debe poder apuntar fuera del laboratorio propio."""
    try:
        dst = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for red in inv.get("redes_laboratorio", []):
        try:
            if dst in ipaddress.ip_network(red, strict=False):
                return True
        except ValueError:
            continue
    return False


# ------------------------------------------------------------------ grafo fijo del diagrama (posiciones en el lienzo)
# plano: control | seguridad | borde | core | acceso | host | objetivo | nube.  x,y en un lienzo ~1240x720.
NODOS = [
    {"id": "internet",    "label": "Internet",    "plano": "nube",      "x": 20,   "y": 80},
    {"id": "vm-atacante",   "label": "vm-atacante",    "plano": "host",      "x": 20,   "y": 265, "nota": "atacante externo"},
    {"id": "switch-borde",     "label": "switch-borde",      "plano": "borde",     "x": 240,  "y": 265, "nota": "Gateway"},
    {"id": "node-ctrl-1", "label": "node-ctrl-1",  "plano": "control",   "x": 360,  "y": 20},
    {"id": "node-ctrl-2", "label": "node-ctrl-2",  "plano": "control",   "x": 535,  "y": 20},
    {"id": "node-ctrl-3", "label": "node-ctrl-3",  "plano": "control",   "x": 710,  "y": 20},
    {"id": "node-sec-1",  "label": "node-sec-1",   "plano": "seguridad", "x": 950,  "y": 20},
    {"id": "node-sec-2",  "label": "node-sec-2",   "plano": "seguridad", "x": 1125,  "y": 20},
    {"id": "sw-core-1",   "label": "sw-core-1",    "plano": "core",      "x": 600,  "y": 205},
    {"id": "sw-core-2",   "label": "sw-core-2",    "plano": "core",      "x": 920,  "y": 205},
    {"id": "sw-acc-1",    "label": "sw-acc-1",     "plano": "acceso",    "x": 600,  "y": 365},
    {"id": "sw-acc-2",    "label": "sw-acc-2",     "plano": "acceso",    "x": 920,  "y": 365},
    {"id": "h1-profesor",    "label": "h1-profesor",     "plano": "host",      "x": 600,  "y": 505, "nota": "interno"},
    {"id": "h2-alumno",  "label": "h2-alumno",   "plano": "host",      "x": 920,  "y": 505, "nota": "interno"},
    {"id": "server",      "label": "server",       "plano": "objetivo",  "x": 1250, "y": 265, "nota": "objetivo"},
]

# kind: enlace | troncal | espejo | control | internet.  El espejo/control se dibujan punteados.
ENLACES = [
    {"de": "internet",    "a": "vm-atacante",   "kind": "internet"},
    {"de": "vm-atacante",   "a": "switch-borde",     "kind": "enlace"},
    {"de": "switch-borde",     "a": "sw-core-1",   "kind": "enlace"},
    {"de": "switch-borde",     "a": "sw-core-2",   "kind": "enlace"},
    {"de": "sw-core-1",   "a": "sw-core-2",   "kind": "troncal"},
    {"de": "sw-core-1",   "a": "sw-acc-1",    "kind": "enlace"},
    {"de": "sw-core-2",   "a": "sw-acc-2",    "kind": "enlace"},
    {"de": "sw-core-1",   "a": "sw-acc-2",    "kind": "enlace"},
    {"de": "sw-core-2",   "a": "sw-acc-1",    "kind": "enlace"},
    {"de": "sw-acc-1",    "a": "h1-profesor",    "kind": "enlace"},
    {"de": "sw-acc-2",    "a": "h2-alumno",  "kind": "enlace"},
    {"de": "sw-core-1",   "a": "server",      "kind": "enlace"},
    {"de": "sw-core-2",   "a": "server",      "kind": "enlace"},
    {"de": "node-sec-1",  "a": "sw-core-1",   "kind": "espejo"},
    {"de": "node-sec-1",  "a": "sw-core-2",   "kind": "espejo"},
    {"de": "node-sec-2",  "a": "sw-core-1",   "kind": "espejo"},
    {"de": "node-sec-2",  "a": "sw-core-2",   "kind": "espejo"},
    {"de": "node-ctrl-1", "a": "sw-core-1",   "kind": "control"},
    {"de": "node-ctrl-2", "a": "sw-core-1",   "kind": "control"},
    {"de": "node-ctrl-3", "a": "sw-core-2",   "kind": "control"},
]

TOPOLOGIA = {"nodos": NODOS, "enlaces": ENLACES}


def hosts_atacantes(inv):
    """Las VM desde las que el War Room permite lanzar un ataque (las marcadas como host en el inventario)."""
    return [n for n, v in inv.get("vms", {}).items() if v.get("rol") == "host"]
