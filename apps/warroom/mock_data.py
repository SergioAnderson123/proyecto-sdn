"""Datos simulados para MOCK_MODE: dejan probar TODA la interfaz del War Room sin tocar ninguna VM.

Simula, de forma realista y coherente entre si:
  - estado de los 14 nodos (casi todos UP; un ataque en curso pone en ALERT al objetivo y a los sensores),
  - tabla de DROPs que crece (contadores de paquetes subiendo) cuando hay un ataque, y caduca cuando no,
  - metricas de los exporters (formato Prometheus) y estado del cluster ONOS,
  - salida linea por linea de cada ataque (nmap, hping3, sqlmap, ping), con pausas, para la consola en vivo.

No tiene estado global propio salvo el de los DROPs/ataque en curso, que vive en una instancia de EstadoMock que
crea server.py. Determinista donde importa (los comandos), con algo de azar donde ayuda al realismo (contadores).
"""
import random
import time

from inventory import TOPOLOGIA
from attacks import PERFILES

# deviceId de ONOS por switch (del slice real), para que el mock muestre la misma regla completa que el modo real.
_DEVICE = {"switch-borde": "of:000052ca28945241", "sw-core-1": "of:00007e3401ecd842", "sw-core-2": "of:000076f83813d34e",
           "sw-acc-1": "of:0000e6925d87354b", "sw-acc-2": "of:0000766a0c84c741"}
# perfil de ataque -> (firma de Suricata, sid, severidad): el "que ataque causo" cada bloqueo.
_FIRMAS = {"nmap": ("LOCAL Port scan SYN", 9000002, 2),
           "syn": ("LOCAL SYN flood", 9000003, 1),
           "syn_interno": ("LOCAL SYN flood", 9000003, 1),
           "sqlmap": ("LOCAL Herramienta de escaneo web (User-Agent)", 9000010, 1),
           "icmp": ("LOCAL ICMP Flood (perimetral)", 9000004, 1)}


def _regla_mock(ip, sw, paquetes, ahora, ms=None, ctx=None):
    """Un DROP simulado con TODOS los campos de una regla real de ONOS (los que pinta el drawer al clicar el switch)."""
    d = {"switch": sw, "deviceId": _DEVICE.get(sw, sw), "ip": ip, "prioridad": 42000,
         "paquetes": paquetes, "bytes": paquetes * 60, "vida_s": 0, "timeout_s": 300, "permanente": False,
         "estado": "ADDED", "tabla": 60, "flow_id": str(abs(hash((ip, sw))) % 10**17),
         "match": [f"IPV4_SRC {ip}/32", "ETH_TYPE ipv4"], "accion": "DROP", "ms": ms, "desde": ahora}
    if ctx:
        d.update(ctx)
    return d


class EstadoMock:
    """Lleva el 'mundo' simulado: que ataque esta en curso y que DROPs hay. server.py lo consulta en cada tick."""

    def __init__(self):
        self.ataque = None            # {"origen":..., "perfil":..., "destino":..., "ip_origen":...} o None
        self.drops = {}               # ip -> {"switch","ip","prioridad","paquetes","ms","desde"}
        self._nodos_caidos = set()
        self.log_integrador = []      # lineas simuladas del integrador
        self.sesiones_revocadas = set()

    # ---- lo que server.py llama ----
    def tick(self):
        """Avanza el mundo un paso (se llama cada ~2 s). Hace crecer los DROPs si hay ataque y caducar si no."""
        ahora = time.time()
        if self.ataque:
            ips = self._ips_del_ataque()
            for i, ip in enumerate(ips):
                d = self.drops.get(ip)
                if not d:
                    firma, sid, _sev = _FIRMAS.get(self.ataque["perfil"], ("LOCAL alerta", 9000000, 2))
                    ctx = {"firma": firma, "sid": sid, "destino": self.ataque["destino"],
                           "mitigacion_ms": round(random.uniform(9, 40), 1),
                           "hora": time.strftime("%H:%M:%S") + f".{random.randint(100, 999)}"}
                    self.drops[ip] = _regla_mock(ip, "switch-borde", 0, ahora, round(random.uniform(9, 22), 1), ctx)
                    # el mismo bloqueo tambien aparece en los dos cores (3 switches por atacante), con 0-2 paquetes
                    for sw in ("sw-core-1", "sw-core-2"):
                        self.drops[f"{ip}@{sw}"] = _regla_mock(ip, sw, random.randint(0, 2), ahora, None, ctx)
                else:
                    d["paquetes"] += random.randint(3, 18)
                    d["bytes"] = d["paquetes"] * 60
                    d["vida_s"] = int(ahora - d["desde"])
        # caducan los DROPs viejos sin ataque (300 s de inactividad, acelerado a ~20 s en mock para que se vea)
        for k, d in list(self.drops.items()):
            if ahora - d["desde"] > 20 and (not self.ataque or d["ip"] not in self._ips_del_ataque()):
                del self.drops[k]

    def estado_nodos(self):
        """id -> 'UP' | 'DOWN' | 'ALERT'. ALERT = el objetivo y los sensores mientras hay un ataque en curso."""
        est = {}
        en_alerta = {"server", "node-sec-1", "node-sec-2", "switch-borde"} if self.ataque else set()
        for n in TOPOLOGIA["nodos"]:
            if n["id"] == "internet":
                continue
            if n["id"] in self._nodos_caidos:
                est[n["id"]] = "DOWN"
            elif n["id"] in en_alerta:
                est[n["id"]] = "ALERT"
            else:
                est[n["id"]] = "UP"
        return est

    def tabla_drops(self):
        return sorted(self.drops.values(), key=lambda d: (d["ip"], d["switch"]))

    def bloqueos_de_prueba(self, prueba, origenes):
        """Simula lo que haria el integrador al correr una prueba del catalogo: DROP, log y sesion revocada."""
        if prueba["esperado"] != "bloqueo":
            return []
        datos = {"h1-profesor": ("10.0.1.100", "sw-acc-1"), "h2-alumno": ("10.0.2.100", "sw-acc-2")}
        salientes = {"server": "203.0.113.103", "vm-atacante": "203.0.113.103"}
        bloqueos = []
        for vm in origenes:
            ip, sw = datos.get(vm, (salientes.get(vm, "203.0.113.103"), "switch-borde"))
            ms = round(random.uniform(10, 40), 1)
            firma = f"LOCAL {prueba['firma']}"
            switches = [sw] if vm in datos else ["switch-borde", "sw-core-1", "sw-core-2"]
            for s in switches:
                self.drops[f"{ip}@{s}"] = _regla_mock(ip, s, random.randint(2, 40), time.time() + 100, ms,
                                                       {"firma": firma, "sid": prueba["sid"], "mitigacion_ms": ms})
            self.log_integrador.append(f"{time.strftime('%H:%M:%S')} INFO BLOQUEO {ip} en {_DEVICE[switches[0]]} "
                                       f"({firma}) flow=1 lectura->201={ms} ms")
            if vm in datos:
                self.sesiones_revocadas.add(vm)
                self.log_integrador.append(f"{time.strftime('%H:%M:%S')} INFO I11: sesion de {ip} -> revocada")
            bloqueos.append({"ip": ip, "firma": firma, "ms": str(ms)})
        return bloqueos

    def reglas_switches(self):
        salida = {}
        for sw in _DEVICE:
            filas = [{"tabla": 0, "prioridad": 40000, "accion": "OUTPUT CONTROLLER", "app": "org.onosproject.core",
                      "paquetes": 120, "bytes": 7200, "estado": "ADDED", "match": ["ETH_TYPE arp"], "tipo": "red"}]
            if sw.startswith(("sw-core", "switch")):
                filas.append({"tabla": 0, "prioridad": 41000, "accion": "OUTPUT NORMAL, ETH DST, OUTPUT 4",
                              "app": "org.campus.r5", "paquetes": 5400, "bytes": 324000, "estado": "ADDED",
                              "match": ["IN_PORT 1", "ETH_TYPE ipv4"], "tipo": "espejo"})
            for d in self.drops.values():
                if d["switch"] == sw:
                    filas.append({"tabla": 0, "prioridad": 42000, "accion": "DROP", "app": "org.campus.r5",
                                  "paquetes": d["paquetes"], "bytes": d["bytes"], "estado": "ADDED",
                                  "match": d["match"], "tipo": "bloqueo"})
            salida[sw] = sorted(filas, key=lambda r: (r["tabla"], -r["prioridad"]))
        return salida

    def sesiones(self):
        base = {"h1-profesor": ("fa:16:3e:b6:96:08", "alumno01@example.org", "of:0000e6925d87354b"),
                "h2-alumno": ("fa:16:3e:71:08:66", "alumno02@example.org", "of:0000766a0c84c741")}
        return {mac: {"username": u, "rol": "Alumno", "vlan": 20, "dpid": d, "port": "1", "metodo": "802.1X"}
                for vm, (mac, u, d) in base.items() if vm not in self.sesiones_revocadas}

    def desbloquear(self, ip):
        """Retira todos los DROPs de una IP (simula r5ctl desbloquear)."""
        for k in [k for k, d in self.drops.items() if d["ip"] == ip]:
            del self.drops[k]

    def alertas(self):
        """Ultimas alertas accionables (como r5ctl alertas); incluye una de sev>2 para mostrar que el IDS ve mas de lo que bloquea."""
        if not self.ataque:
            return []
        firma, sid, sev = _FIRMAS.get(self.ataque["perfil"], ("LOCAL alerta", 9000000, 2))
        ip, dst, base = self.ataque["ip_origen"], self.ataque["destino"], time.time()
        filas = [{"hora": time.strftime("%H:%M:%S", time.localtime(base - i * 0.4)) + f".{random.randint(100, 999)}",
                  "origen": ip, "destino": dst, "puerto": str(random.randint(1, 1024)), "sev": sev, "firma": firma}
                 for i in range(6)]
        filas.append({"hora": time.strftime("%H:%M:%S", time.localtime(base - 3)) + f".{random.randint(100, 999)}",
                      "origen": ip, "destino": dst, "puerto": "0", "sev": 3, "firma": "LOCAL trafico anomalo (no accionable)"})
        return filas

    def espejo(self):
        """Estado del espejo por switch (reglas / paquetes copiados), creciendo si hay ataque."""
        p = (int(time.time()) % 500) * (3 if self.ataque else 1)
        return {"switch-borde": {"reglas": 6, "paquetes": p + 614},
                "sw-core-1": {"reglas": 6, "paquetes": p // 3},
                "sw-core-2": {"reglas": 6, "paquetes": p // 4}}

    def telemetria(self):
        alertas = random.randint(40, 120) if self.ataque else random.randint(0, 3)
        return {
            "onos": [{"id": f"node-ctrl-{i}", "estado": "READY"} for i in (1, 2, 3)],
            "sensores": {
                "node-sec-1": {"docker": {"r5-suricata": "up", "r5-integrador": "up", "r5-exporter": "up"},
                               "alertas_ultimo_minuto": alertas,
                               "paquetes_capturados": 100000 + int(time.time()) % 50000,
                               "bloqueo_ms_p95": round(random.uniform(11, 18), 1)},
                "node-sec-2": {"docker": {"r5-suricata": "up", "r5-integrador": "up"},
                               "alertas_ultimo_minuto": alertas,
                               "paquetes_capturados": 98000 + int(time.time()) % 50000,
                               "bloqueo_ms_p95": round(random.uniform(11, 18), 1)},
            },
        }

    def metricas_prometheus(self, sensor):
        """Texto en formato Prometheus, como lo devolveria :9108/metrics, para que telemetry.py lo pueda parsear igual."""
        a = random.randint(40, 120) if self.ataque else random.randint(0, 3)
        return (f"# HELP r5_dispositivos_conectados hosts\n"
                f"r5_dispositivos_conectados 3\n"
                f"r5_alertas_ultimo_minuto {a}\n"
                f"r5_bloqueo_alerta_a_201_ms {round(random.uniform(11, 18), 1)}\n"
                f"r5_suricata_paquetes_capturados_total {100000 + int(time.time()) % 50000}\n")

    # ---- ataque ----
    def iniciar_ataque(self, origen, perfil, destino, ip_origen):
        self.ataque = {"origen": origen, "perfil": perfil, "destino": destino, "ip_origen": ip_origen}

    def detener_ataque(self):
        self.ataque = None

    def _ips_del_ataque(self):
        # nmap/syn/sqlmap/icmp desde vm-atacante salen de su IP; un flood podria simular varios origenes, pero aqui
        # cada perfil usa una sola IP de origen (la del host atacante).
        return [self.ataque["ip_origen"]] if self.ataque else []


def salida_de_ataque(perfil, destino, ip_origen):
    """Generador: va soltando las lineas que imprimiria el ataque `perfil`, con pausas realistas. server.py lo
    consume en un hilo y manda cada linea por SSE. Termina solo (los perfiles mock son acotados)."""
    nombre = PERFILES[perfil]["nombre"]
    yield f"$ {PERFILES[perfil]['construir'](destino)}"
    time.sleep(0.3)
    if perfil == "nmap":
        yield f"Starting Nmap 7.94 ( https://nmap.org ) desde {ip_origen}"
        time.sleep(0.4)
        yield f"Nmap scan report for {destino}"
        time.sleep(0.3)
        yield "Host is up (0.00032s latency)."
        for p, s in [(22, "open"), (80, "open"), (443, "open"), (3306, "filtered"), (8080, "closed")]:
            time.sleep(0.25)
            yield f"Discovered port {p}/tcp {s} on {destino}"
        time.sleep(0.3)
        yield "Nmap done: 1 IP address (1 host up) scanned in 2.6 seconds"
    elif perfil in ("syn", "syn_interno"):
        yield f"HPING {destino} (eth0 {destino}): S set, 40 headers + 0 data bytes"
        for i in range(0, 2000, 250):
            time.sleep(0.3)
            yield f"  ... {i+250} paquetes SYN enviados a {destino}:{8001 if perfil == 'syn_interno' else 8101}"
        time.sleep(0.3)
        yield "--- estadisticas hping ---"
        yield "2000 paquetes transmitidos, 0 respuestas (100% filtrados -> el DROP esta activo)"
    elif perfil == "sqlmap":
        for linea in ["[*] iniciando sqlmap en modo batch",
                      "[INFO] probando conexion a la URL objetivo",
                      "[INFO] comprobando si el parametro 'id' es dinamico",
                      "[WARNING] el objetivo no responde (posible DROP del IDS perimetral)",
                      "[INFO] probando inyeccion SQL en el parametro GET 'id'",
                      "[CRITICAL] la conexion se restablecio: el trafico fue bloqueado",
                      "[*] finalizado"]:
            time.sleep(0.5)
            yield linea
    elif perfil == "icmp":
        yield f"HPING {destino} (eth0 {destino}): icmp mode set, 28 headers + 0 data bytes"
        for i in range(0, 1000, 150):
            time.sleep(0.3)
            yield f"  ... {i+150} paquetes ICMP enviados a {destino}"
        yield "1000 paquetes transmitidos"
    yield f"[fin del ataque simulado: {nombre}]"
