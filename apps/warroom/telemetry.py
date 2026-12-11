"""Telemetria REAL del laboratorio para el War Room (modo no-mock). Todo con la biblioteca estandar: urllib para
ONOS REST y para raspar las metricas Prometheus del exporter, y SSH (ssh_manager) para el estado de las VM, los
contenedores y los DROPs. Nada de esto crashea: una VM o un controlador caido se reporta como DOWN, no revienta.

Reusa lo que ya funciona en R5:
  - los DROPs salen de `r5ctl bloqueos` (docker exec en un sensor), que ya agrega los tres switches con su nombre
    amigable (switch-borde, sw-core-1, sw-core-2) y los paquetes descartados -> el mismo origen que usa apps/tablero.
  - las metricas salen de :9108/metrics del r5-exporter (formato Prometheus).
"""
import base64
import concurrent.futures
import json
import re
import shlex
import urllib.parse
import urllib.request

LINEA_BLOQUEO = re.compile(r"^(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\s+(?P<switch>\S+)\s+(?P<prioridad>\d+)\s+(?P<paquetes>\d+)\s+(?P<vida>\d+)\s*s")
ALERTA_RE = re.compile(r"^(?P<hora>\d{2}:\d{2}:\d{2}\.\d+)\s+(?P<origen>\S+)\s+(?P<destino>\S+)\s+(?P<puerto>\S+)\s+(?P<sev>\d+)\s+(?P<firma>.+?)\s*$")
ESPEJO_RE = re.compile(r"^(?P<switch>\S+):\s+(?P<reglas>\d+)\s+reglas,\s+(?P<paquetes>\d+)\s+paquetes")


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


# ---------------------------------------------------------------- DROPs
# Preferimos leer los flujos DIRECTO de ONOS REST (/flows/application/<app_id>): trae la regla COMPLETA (match, accion,
# prioridad, paquetes, bytes, vida, timeout, estado, tabla, flow_id), que es lo que el drawer muestra al clicar un switch.
# Si ONOS no responde, caemos al texto de `r5ctl bloqueos` por SSH (basico, pero nunca deja el panel vacio por un fallo REST).
_ALIAS_SWITCH = {"switch-borde": "switch-borde"}   # nombre del core en topologia.yaml -> id del nodo en el mapa del War Room


def _criterio_str(c):
    """Un criterio de selector de ONOS a texto legible: 'IPV4_SRC 203.0.113.103/32', 'ETH_TYPE ipv4', 'IP_PROTO 6'..."""
    t = c.get("type", "?")
    for k in ("ip", "mac", "ethType", "protocol", "tcpPort", "udpPort", "vlanId", "port"):
        if k in c:
            return f"{t} {c[k]}"
    extra = {k: v for k, v in c.items() if k != "type"}
    return f"{t} {extra}" if extra else t


def _flujos_onos_r5(inv):
    """Lista de flujos de la app R5 leidos de ONOS REST, o None si ningun nodo respondio."""
    import os
    onos = inv.get("onos", {})
    app_id = onos.get("app_id", "org.campus.r5")
    usuario = onos.get("usuario", "onos")
    password = os.environ.get(onos.get("password_env", "ONOS_PASS"), "")
    for url in onos.get("urls", []):
        cuerpo = _http(f"{url}/flows/application/{app_id}", usuario, password, timeout=6)
        if cuerpo:
            try:
                return json.loads(cuerpo).get("flows", [])
            except ValueError:
                continue
    return None


def _dispositivo_a_nodo(inv):
    """deviceId de ONOS -> id del nodo en el mapa (desde el campo 'device' del inventario)."""
    return {v["device"]: n for n, v in inv.get("vms", {}).items() if v.get("device")}


def tabla_drops(inv, remoto):
    """DROPs activos de R5, con TODOS los datos de la regla. Cada fila:
    {switch (id de nodo), deviceId, ip, prioridad, paquetes, bytes, vida_s, timeout_s, permanente, estado, tabla,
     flow_id, match [textos], accion, ms}. Lee de ONOS REST; si falla, cae al texto de r5ctl por SSH (campos basicos)."""
    flujos = _flujos_onos_r5(inv)
    if flujos is not None:
        dev2nodo = _dispositivo_a_nodo(inv)
        filas = []
        for f in flujos:
            crit = f.get("selector", {}).get("criteria", [])
            ip = next((c.get("ip", "").split("/")[0] for c in crit if c.get("type") == "IPV4_SRC"), None)
            instr = f.get("treatment", {}).get("instructions", [])
            por = "origen"
            if not ip and all(i.get("type") == "NOACTION" for i in instr):    # DROP por IP destino (C9); el espejo si reenvia
                ip = next((c.get("ip", "").split("/")[0] for c in crit if c.get("type") == "IPV4_DST"), None)
                por = "destino"
            if not ip:
                continue
            accion = "FORWARD" if any(i.get("type") == "OUTPUT" for i in instr) else "DROP"
            dev = f.get("deviceId", "")
            filas.append({
                "switch": dev2nodo.get(dev, dev), "deviceId": dev, "ip": ip, "por": por,
                "prioridad": f.get("priority"), "paquetes": f.get("packets", 0), "bytes": f.get("bytes", 0),
                "vida_s": f.get("life", 0), "timeout_s": f.get("timeout", 0),
                "permanente": bool(f.get("isPermanent")), "estado": f.get("state"),
                "tabla": f.get("tableId"), "flow_id": str(f.get("id", "")),
                "match": [_criterio_str(c) for c in crit], "accion": accion, "ms": None,
            })
        return sorted(filas, key=lambda d: (d["ip"], str(d["switch"])))
    return _tabla_drops_ssh(inv, remoto)


def _tabla_drops_ssh(inv, remoto):
    """Respaldo: lee `r5ctl bloqueos` (texto) por SSH en el primer sensor que responda. Campos basicos."""
    sensores = [v["ip"] for n, v in inv["vms"].items() if v.get("rol") == "seguridad" and v.get("ip")]
    for ip in sensores:
        rc, out = remoto.correr(ip, "docker exec r5-integrador r5ctl bloqueos", timeout=12, como_raiz=True)
        if rc == 0:
            filas = []
            for linea in out.splitlines():
                m = LINEA_BLOQUEO.match(linea.strip())
                if m:
                    d = m.groupdict()
                    sw = _ALIAS_SWITCH.get(d["switch"], d["switch"])
                    filas.append({"switch": sw, "ip": d["ip"], "prioridad": int(d["prioridad"]),
                                  "paquetes": int(d["paquetes"]), "ms": None, "vida_s": int(d["vida"])})
            return filas
    return []


# ---------------------------------------------------------------- estado de los 14 nodos
# ---------------------------------------------------------------- contexto de incidentes, alertas y espejo (1 lectura SSH)
def extras_integrador(inv, remoto):
    """Una sola lectura SSH al primer sensor que responda: contexto de cada bloqueo (state.json del integrador),
    ultimas alertas accionables y estado del espejo por switch. Nunca lanza: si falla, devuelve estructuras vacias.
    -> {"incidentes": {ip: {firma, sid, destino, proto, donde, sensor, mitigacion_ms, hora}}, "alertas": [...], "espejo": {nodo: {reglas, paquetes}}}"""
    sensores = [v["ip"] for n, v in inv["vms"].items() if v.get("rol") == "seguridad" and v.get("ip")]
    inner = ("cat /var/lib/integrador/state.json 2>/dev/null; echo @@@ALERTAS@@@; "
             "r5ctl alertas -n 8 2>/dev/null; echo @@@ESTADO@@@; r5ctl estado 2>/dev/null")
    cmd = f"docker exec r5-integrador sh -c {shlex.quote(inner)}"
    for ip in sensores:
        rc, out = remoto.correr(ip, cmd, timeout=15, como_raiz=True)
        if rc == 0 and out:
            state_txt, _, resto = out.partition("@@@ALERTAS@@@")
            alertas_txt, _, estado_txt = resto.partition("@@@ESTADO@@@")
            return {"incidentes": _parse_incidentes(state_txt),
                    "alertas": _parse_alertas(alertas_txt),
                    "espejo": _parse_espejo(estado_txt)}
    return {"incidentes": {}, "alertas": [], "espejo": {}}


def _parse_incidentes(state_txt):
    """state.json del integrador -> {ip: contexto del bloqueo}. La latencia de mitigacion = (t_201 - t_lectura)."""
    try:
        st = json.loads(state_txt)
    except (ValueError, TypeError):
        return {}
    inc = {}
    for ip, v in (st.get("bloqueadas") or {}).items():
        if not isinstance(v, dict):
            continue
        tl, t2 = v.get("t_lectura"), v.get("t_201")
        mms = round((t2 - tl) * 1000, 1) if isinstance(tl, (int, float)) and isinstance(t2, (int, float)) else None
        ta = v.get("t_alerta") or ""
        inc[ip] = {"firma": v.get("firma"), "sid": v.get("sid"), "destino": v.get("destino"),
                   "proto": v.get("proto"), "donde": v.get("donde"), "sensor": v.get("sensor"),
                   "mitigacion_ms": mms, "hora": ta[11:23] if isinstance(ta, str) and len(ta) > 11 else None}
    return inc


def _parse_alertas(txt):
    """Tabla de `r5ctl alertas` -> [{hora, origen, destino, puerto, sev, firma}]."""
    filas = []
    for linea in (txt or "").splitlines():
        m = ALERTA_RE.match(linea.strip())
        if m:
            d = m.groupdict()
            filas.append({"hora": d["hora"], "origen": d["origen"], "destino": d["destino"],
                          "puerto": d["puerto"], "sev": int(d["sev"]), "firma": d["firma"].strip()})
    return filas


def _parse_espejo(txt):
    """Seccion 'Espejo al IDS' de `r5ctl estado` -> {nodo: {reglas, paquetes}} (con el nombre de nodo del War Room)."""
    esp = {}
    for linea in (txt or "").splitlines():
        m = ESPEJO_RE.match(linea.strip())
        if m:
            sw = _ALIAS_SWITCH.get(m["switch"], m["switch"])
            esp[sw] = {"reglas": int(m["reglas"]), "paquetes": int(m["paquetes"])}
    return esp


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
                if not nombre and len(nodos) == 1:
                    # ONOS de un solo nodo puede anunciarse con otra IP (en el slice, 10.50.0.2):
                    # es la VM a la que se le acaba de preguntar.
                    nombre = ip_a_nombre.get(urllib.parse.urlsplit(url).hostname)
                if nombre:
                    # tras un reinicio brusco ONOS puede quedarse en ACTIVE (sirve igual: switches, apps y flujos funcionan)
                    activos[nombre] = (nd.get("status") in ("READY", "ACTIVE") or nd.get("state") in ("READY", "ACTIVE"))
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


# ---------------------------------------------------------------- reglas de los switches, sesiones e integrador
def _onos(inv, ruta, metodo="GET", timeout=8):
    """Peticion a ONOS probando cada URL del inventario. Devuelve el cuerpo (str) o None si ninguna respondio."""
    import os
    onos = inv.get("onos", {})
    password = os.environ.get(onos.get("password_env", "ONOS_PASS"), "")
    cred = base64.b64encode(f"{onos.get('usuario', 'onos')}:{password}".encode()).decode()
    for url in onos.get("urls", []):
        try:
            req = urllib.request.Request(url + ruta, method=metodo, headers={"Authorization": f"Basic {cred}"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            continue
    return None


def _accion_str(instr):
    """Instrucciones de un flujo ONOS en texto corto: 'DROP', 'OUTPUT 3', 'GOTO tabla 20'..."""
    partes = []
    for i in instr:
        t = i.get("type")
        if t == "OUTPUT":
            partes.append(f"OUTPUT {i.get('port')}")
        elif t == "TABLE":
            partes.append(f"GOTO {i.get('tableId')}")
        elif t == "GROUP":
            partes.append(f"GRUPO {i.get('groupId')}")
        elif t == "L2MODIFICATION":
            partes.append(i.get("subtype", "L2").replace("_", " "))
        elif t == "L3MODIFICATION":
            partes.append(i.get("subtype", "L3").replace("_", " "))
        elif t != "NOACTION":
            partes.append(str(t))
    return ", ".join(partes) or "DROP"


def clasificar_regla(prioridad, accion, app):
    """bloqueo (R5/R4 o lista negra de sesion) | espejo (copia al IDS) | red (todo lo demas)."""
    if accion == "DROP" and prioridad in (42000, 45000):
        return "bloqueo"
    if "r5" in (app or "") and accion != "DROP":
        return "espejo"
    return "red"


def reglas_switches(inv):
    """{switch: [regla]} con todas las reglas instaladas, ordenadas por tabla y prioridad. None si ONOS no responde."""
    salida = {}
    for nombre, v in inv.get("vms", {}).items():
        dev = v.get("device")
        if not dev:
            continue
        cuerpo = _onos(inv, f"/flows/{urllib.parse.quote(dev, safe=':')}")
        if cuerpo is None:
            return None
        filas = []
        for f in json.loads(cuerpo).get("flows", []):
            accion = _accion_str(f.get("treatment", {}).get("instructions", []))
            app = f.get("appId", "")
            filas.append({"tabla": f.get("tableId", 0), "prioridad": f.get("priority", 0), "accion": accion, "app": app,
                          "paquetes": f.get("packets", 0), "bytes": f.get("bytes", 0), "estado": f.get("state"),
                          "match": [_criterio_str(c) for c in f.get("selector", {}).get("criteria", [])],
                          "tipo": clasificar_regla(f.get("priority", 0), accion, app)})
        salida[nombre] = sorted(filas, key=lambda r: (r["tabla"], -r["prioridad"]))
    return salida


def sesiones(inv):
    """{mac: sesion} del Policy Mapper, o None si no responde."""
    urls = inv.get("policy_mapper") or ["http://192.168.201.2:5000"]
    for url in ([urls] if isinstance(urls, str) else urls):
        cuerpo = _http(f"{url}/sessions")
        if cuerpo:
            try:
                return {k.lower(): v for k, v in json.loads(cuerpo).get("sessions", {}).items()}
            except ValueError:
                continue
    return None


def logs_integrador(inv, remoto, cola=60, desde_s=None):
    """{sensor: [lineas]} del log del contenedor r5-integrador de cada sensor."""
    opcion = f"--since {int(desde_s)}s" if desde_s else f"--tail {int(cola)}"
    salida = {}
    for nombre, v in inv.get("vms", {}).items():
        if v.get("rol") == "seguridad" and v.get("ip"):
            rc, out = remoto.correr(v["ip"], f"docker logs {opcion} r5-integrador 2>&1", timeout=15, como_raiz=True)
            salida[nombre] = out.splitlines() if rc == 0 else [f"(sin acceso al integrador: {(out or '').strip()[:120]})"]
    return salida


def borrar_bloqueos_por_mac(inv, macs):
    """Borra las reglas 45000 cuyo origen sea una de `macs` (lo mismo que desbloquear.sh). -> [(mac, device)]."""
    cuerpo = _onos(inv, "/flows", timeout=15)
    quitadas = []
    for f in json.loads(cuerpo).get("flows", []) if cuerpo else []:
        origen = [c.get("mac", "").lower() for c in f.get("selector", {}).get("criteria", []) if c.get("type") == "ETH_SRC"]
        if f.get("priority") == 45000 and origen and origen[0] in macs:
            if _onos(inv, f"/flows/{f['deviceId']}/{f['id']}", "DELETE") is not None:
                quitadas.append((origen[0], f["deviceId"]))
    return quitadas


def olvidar_hosts_suplantados(inv, macs):
    """Tras el ARP spoofing ONOS recuerda al equipo con la IP del gateway (10.0.x.254): se borra ese host."""
    cuerpo = _onos(inv, "/hosts")
    olvidados = []
    for h in json.loads(cuerpo).get("hosts", []) if cuerpo else []:
        mac = (h.get("mac") or "").lower()
        if mac in macs and any(ip.endswith(".254") for ip in h.get("ipAddresses", [])):
            _, _, vlan = h.get("id", "/None").partition("/")
            if _onos(inv, f"/hosts/{h['mac']}/{vlan or 'None'}", "DELETE") is not None:
                olvidados.append(mac)
    return olvidados
