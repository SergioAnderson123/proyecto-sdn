"""Telemetria REAL del laboratorio para el War Room (modo no-mock). Todo con la biblioteca estandar: urllib para
ONOS REST y para raspar las metricas Prometheus del exporter, y SSH (ssh_manager) para el estado de las VM, los
contenedores y los DROPs. Nada de esto crashea: una VM o un controlador caido se reporta como DOWN, no revienta.

Reusa lo que ya funciona en R5:
  - los DROPs salen de `r5ctl bloqueos` (docker exec en un sensor), que ya agrega los tres switches con su nombre
    amigable (sw-edge, sw-core-1, sw-core-2) y los paquetes descartados -> el mismo origen que usa R5/tablero.
  - las metricas salen de :9108/metrics del r5-exporter (formato Prometheus).
"""
import base64
import concurrent.futures
import json
import re
import urllib.request

LINEA_BLOQUEO = re.compile(r"^(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\s+(?P<switch>\S+)\s+(?P<prioridad>\d+)\s+(?P<paquetes>\d+)\s+(?P<vida>\d+)\s*s")


def _http(url, usuario=None, password=None, timeout=4):
    """GET sencillo; devuelve el cuerpo como texto o None si falla (nunca lanza)."""
    try:
        req = urllib.request.Request(url)
        if usuario is not None:
            cred = base64.b64encode(f"{usuario}:{password}".encode()).decode()
            req.add_header("Authorization", f"Basic {cred}")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return None


def parse_prometheus(texto):
    """Lineas 'nombre valor' (ignora comentarios y etiquetas simples) -> {nombre: float}."""
    met = {}
    for linea in (texto or "").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        partes = linea.split()
        if len(partes) >= 2:
            nombre = partes[0].split("{")[0]
            try:
                met[nombre] = float(partes[-1])
            except ValueError:
                continue
    return met


# ---------------------------------------------------------------- DROPs (via r5ctl en un sensor)
def tabla_drops(inv, remoto):
    """[{switch, ip, prioridad, paquetes, ms, vida_s}] leido de r5ctl bloqueos en el primer sensor que responda."""
    sensores = [v["ip"] for n, v in inv["vms"].items() if v.get("rol") == "seguridad" and v.get("ip")]
    for ip in sensores:
        rc, out = remoto.correr(ip, "docker exec r5-integrador r5ctl bloqueos", timeout=12, como_raiz=True)
        if rc == 0:
            filas = []
            for linea in out.splitlines():
                m = LINEA_BLOQUEO.match(linea.strip())
                if m:
                    d = m.groupdict()
                    filas.append({"switch": d["switch"], "ip": d["ip"], "prioridad": int(d["prioridad"]),
                                  "paquetes": int(d["paquetes"]), "ms": None, "vida_s": int(d["vida"])})
            return filas
    return []


# ---------------------------------------------------------------- estado de los 14 nodos
def estado_nodos(inv, remoto, drops):
    """id -> 'UP' | 'DOWN' | 'ALERT'. Un switch con DROPs activos es ALERT. El resto, UP/DOWN segun responda por SSH
    (o, para los controladores, segun ONOS). Se consulta en paralelo para no tardar 14 x timeout."""
    switches_con_drop = {d["switch"] for d in drops}
    estado_onos = _estado_cluster_onos(inv)                 # id de nodo ONOS -> READY/activo
    vms = inv["vms"]

    def uno(nombre, v):
        if nombre in switches_con_drop:
            return nombre, "ALERT"
        if v.get("rol") == "control":
            return nombre, "UP" if estado_onos.get(nombre) else "DOWN"
        ip = v.get("ip")
        if not ip:
            return nombre, "DOWN"       # sin IP de gestion no se puede comprobar
        return nombre, ("UP" if remoto.vivo(ip) else "DOWN")

    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        res = dict(ex.map(lambda kv: uno(*kv), vms.items()))
    return res


def _estado_cluster_onos(inv):
    """nombre de VM de control -> True si su nodo ONOS esta activo. Mapea por IP entre inventory y /cluster de ONOS."""
    onos = inv.get("onos", {})
    urls = onos.get("urls", [])
    import os
    password = os.environ.get(onos.get("password_env", "ONOS_PASS"), "")
    ip_a_nombre = {v["ip"]: n for n, v in inv["vms"].items() if v.get("rol") == "control" and v.get("ip")}
    for url in urls:
        cuerpo = _http(f"{url}/cluster", onos.get("usuario", "onos"), password)
        if cuerpo:
            try:
                nodos = json.loads(cuerpo).get("nodes", [])
            except ValueError:
                continue
            activos = {}
            for nd in nodos:
                nombre = ip_a_nombre.get(nd.get("ip"))
                if nombre:
                    activos[nombre] = (nd.get("status") == "READY" or nd.get("state") == "READY")
            if activos:
                return activos
    return {}


# ---------------------------------------------------------------- telemetria (controladores, sensores, metricas)
def telemetria(inv, remoto):
    import os
    onos = inv.get("onos", {})
    password = os.environ.get(onos.get("password_env", "ONOS_PASS"), "")
    estado_onos = _estado_cluster_onos(inv)
    ctrl = [{"id": n, "estado": "READY" if estado_onos.get(n) else "DOWN"}
            for n, v in inv["vms"].items() if v.get("rol") == "control"]

    sensores = {}
    for nombre, url in inv.get("exporters", {}).items():
        met = parse_prometheus(_http(url))
        docker = _docker_ps(inv, remoto, nombre)
        sensores[nombre] = {
            "docker": docker,
            "alertas_ultimo_minuto": int(met.get("r5_alertas_ultimo_minuto", 0)) if met else None,
            "paquetes_capturados": int(met.get("r5_suricata_paquetes_capturados_total", 0)) if met else None,
            "bloqueo_ms_p95": met.get("r5_bloqueo_alerta_a_201_ms") if met else None,
        }
    return {"onos": ctrl, "sensores": sensores}


def _docker_ps(inv, remoto, nombre_vm):
    """Nombre de contenedor -> 'up'/'down' en la VM `nombre_vm`, segun su lista esperada en el inventario."""
    v = inv["vms"].get(nombre_vm, {})
    esperados = v.get("docker", [])
    ip = v.get("ip")
    if not esperados or not ip:
        return {}
    rc, out = remoto.correr(ip, "docker ps --format '{{.Names}} {{.Status}}'", timeout=10, como_raiz=True)
    arriba = set()
    if rc == 0:
        for linea in out.splitlines():
            partes = linea.split()
            if len(partes) >= 2 and partes[1].lower().startswith("up"):
                arriba.add(partes[0])
    return {c: ("up" if c in arriba else "down") for c in esperados}
