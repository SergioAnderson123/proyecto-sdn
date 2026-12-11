#!/usr/bin/env python3
"""War Room de R5: una sola pagina (dark, tipo SOC) para ver en vivo la topologia de las 14 VM, el estado de los
controladores y sensores, los DROPs en los switches, y lanzar ataques controlados desde los hosts del laboratorio.

Corre FUERA de las VM (en tu laptop o un nodo de monitoreo): habla con el laboratorio solo por SSH, ONOS REST y
las metricas :9108. Sin dependencias (biblioteca estandar); el navegador recibe todo en vivo por SSE y manda las
acciones (lanzar/parar ataque) por POST.

    MOCK_MODE=1 python3 apps/warroom/server.py      # todo simulado, sin tocar ninguna VM (para probar la interfaz)
    python3 apps/warroom/server.py                  # real: usa config/inventory.json (copiar de inventory.example.json)

Variables: MOCK_MODE (0/1), R5_WARROOM_PUERTO (8800), R5_PASS (contrasena de ubuntu para el sudo remoto, modo real),
           ONOS_PASS (password de ONOS REST, modo real).
"""
import json
import os
import queue
import re
import shlex
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import attacks
import inventory
import mock_data
import pruebas
import runner
import ssh_manager
import telemetry

MOCK = os.environ.get("MOCK_MODE", "0") in ("1", "true", "True")
PUERTO = int(os.environ.get("R5_WARROOM_PUERTO", "8800"))
INTERVALO = 2.5 if MOCK else 4.0
STATIC = os.path.join(AQUI, "static")

INV = inventory.cargar_inventario()
REMOTO = None if MOCK else ssh_manager.Remoto(INV)
ESTADO_MOCK = mock_data.EstadoMock() if MOCK else None

# -------------------------------------------------------------------------------- difusion SSE
_clientes = []
_lock = threading.Lock()
_ultimo_snapshot = None


def difundir(evento, datos):
    msg = f"event: {evento}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n"
    with _lock:
        muertos = []
        for q in _clientes:
            try:
                q.put_nowait(msg)
            except queue.Full:
                muertos.append(q)
        for q in muertos:
            _clientes.remove(q)


# -------------------------------------------------------------------------------- ataques en curso (uno por origen)
_ataques = {}            # origen -> Ataque (real) | {"stop": Event} (mock)
_lock_ataques = threading.Lock()


def lanzar_ataque(origen, perfil, destino):
    """Valida y lanza. Devuelve (ok, mensaje). El destino SOLO puede ser del laboratorio (inventory.destino_permitido)."""
    if perfil not in attacks.PERFILES:
        return False, f"perfil desconocido: {perfil}"
    if origen not in inventory.hosts_atacantes(INV):
        return False, f"origen no permitido: {origen}"
    if not inventory.destino_permitido(INV, destino):
        return False, f"destino fuera del laboratorio: {destino} (solo se permiten las redes de inventory.redes_laboratorio)"
    with _lock_ataques:
        if origen in _ataques:
            return False, f"ya hay un ataque en curso desde {origen}; detenlo primero"
        if MOCK:
            parar = threading.Event()
            _ataques[origen] = {"stop": parar, "perfil": perfil}
            ip_origen = INV["vms"][origen].get("ip") or "10.0.0.x"
            ESTADO_MOCK.iniciar_ataque(origen, perfil, destino, ip_origen)
            threading.Thread(target=_correr_mock, args=(origen, perfil, destino, ip_origen, parar), daemon=True).start()
        else:
            ip_origen = INV["vms"][origen].get("ip")
            if not ip_origen:
                return False, f"{origen} no tiene IP de gestion en el inventario"
            at = ssh_manager.Ataque(REMOTO, ip_origen, perfil, destino)
            _ataques[origen] = at
            at.iniciar(on_line=lambda t: difundir("ataque", {"origen": origen, "linea": t}),
                       on_fin=lambda: _fin_ataque(origen))
    difundir("ataque_inicio", {"origen": origen, "perfil": perfil, "destino": destino})
    return True, "lanzado"


def _correr_mock(origen, perfil, destino, ip_origen, parar):
    for linea in mock_data.salida_de_ataque(perfil, destino, ip_origen):
        if parar.is_set():
            difundir("ataque", {"origen": origen, "linea": "[STOP] ataque detenido por el operador"})
            break
        difundir("ataque", {"origen": origen, "linea": linea})
    _fin_ataque(origen)


def _fin_ataque(origen):
    with _lock_ataques:
        _ataques.pop(origen, None)
    if MOCK and ESTADO_MOCK:
        ESTADO_MOCK.detener_ataque()
    difundir("ataque_fin", {"origen": origen})


def detener_ataque(origen):
    with _lock_ataques:
        a = _ataques.get(origen)
    if not a:
        return False, f"no hay ataque en curso desde {origen}"
    if MOCK:
        a["stop"].set()
    else:
        a.detener()
        _fin_ataque(origen)
    return True, "detenido"


# -------------------------------------------------------------------------------- pruebas del plan (R4 y R5)
_tarea = {"nombre": None, "corrida": None}      # solo una prueba o recuperacion a la vez
_resultados = {}                                # clave -> ultimo veredicto, para pintarlo al recargar la pagina


def _emitir(linea):
    difundir("ataque", {"origen": "prueba", "linea": linea})


def _ips_bloqueadas():
    return sorted({d["ip"] for d in (_ultimo_snapshot or {}).get("drops", [])})


def _en_segundo_plano(nombre, trabajo, corrida=None):
    """Ocupa el turno y corre `trabajo` en un hilo. Devuelve (ok, mensaje)."""
    with _lock_ataques:
        if _tarea["nombre"]:
            return False, f"espera a que termine: {_tarea['nombre']}"
        _tarea.update(nombre=nombre, corrida=corrida)

    def correr():
        try:
            trabajo()
        except Exception as e:                  # se informa en la consola; el turno siempre se libera
            _emitir(f"ERROR: {e}")
        finally:
            with _lock_ataques:
                _tarea.update(nombre=None, corrida=None)
            resultado = corrida.resultado if corrida else None
            if resultado:
                _resultados[resultado["clave"]] = resultado
            difundir("prueba_fin", {"resultado": resultado})

    difundir("prueba_inicio", {"nombre": nombre, "clave": corrida.prueba["clave"] if corrida else None})
    threading.Thread(target=correr, daemon=True).start()
    return True, "lanzado"


def lanzar_prueba(clave):
    prueba = pruebas.PRUEBAS.get(clave)
    if not prueba:
        return False, f"prueba desconocida: {clave}"
    ya = sorted(pruebas.ips_afectadas(prueba) & set(_ips_bloqueadas()))
    if ya:
        return False, f"{', '.join(ya)} sigue bloqueada: pulsa 'Recuperar laboratorio' primero"
    corrida = runner.Corrida(INV, REMOTO, prueba, _emitir, mock=ESTADO_MOCK)
    return _en_segundo_plano(f"{prueba['req']} prueba {prueba['n']}", corrida.ejecutar, corrida)


def detener_prueba():
    corrida = _tarea["corrida"]
    if not corrida:
        return False, "no hay ninguna prueba en curso"
    corrida.detener()
    return True, "detenida"


def recuperar_laboratorio():
    ips = _ips_bloqueadas()
    return _en_segundo_plano("recuperacion",
                             lambda: runner.recuperar(INV, REMOTO, _emitir, ips, mock=ESTADO_MOCK))


# -------------------------------------------------------------------------------- vistas bajo demanda
def vista_reglas():
    reglas = ESTADO_MOCK.reglas_switches() if MOCK else telemetry.reglas_switches(INV)
    return {"ok": reglas is not None, "switches": reglas or {}}


def vista_integrador():
    if MOCK:
        return {"sensores": {"node-sec-1": ESTADO_MOCK.log_integrador[-60:], "node-sec-2": []}}
    return {"sensores": telemetry.logs_integrador(INV, REMOTO)}


def vista_sesiones():
    ses = ESTADO_MOCK.sesiones() if MOCK else telemetry.sesiones(INV)
    return {"ok": ses is not None, "sesiones": ses or {}}


# -------------------------------------------------------------------------------- accion: desbloquear una IP
def desbloquear(ip):
    """Retira el bloqueo de `ip` (r5ctl desbloquear en un sensor). Accion de escritura, disparada desde el drawer."""
    ip = (ip or "").strip()
    if not IP_RE.match(ip):
        return False, "IP invalida"
    if MOCK:
        ESTADO_MOCK.desbloquear(ip)
        return True, f"{ip} desbloqueada (mock)"
    sensores = [v["ip"] for n, v in INV["vms"].items() if v.get("rol") == "seguridad" and v.get("ip")]
    cmd = f"docker exec r5-integrador r5ctl desbloquear {shlex.quote(ip)}"
    for sip in sensores:
        rc, out = REMOTO.correr(sip, cmd, timeout=15, como_raiz=True)
        if rc == 0:
            return True, ((out or "").strip()[:200] or "desbloqueada")
    return False, "no se pudo desbloquear (sin sensor que responda)"


# -------------------------------------------------------------------------------- poller: snapshot periodico
def _snapshot():
    if MOCK:
        ESTADO_MOCK.tick()
        return {"nodos": ESTADO_MOCK.estado_nodos(), "drops": ESTADO_MOCK.tabla_drops(),
                "alertas": ESTADO_MOCK.alertas(), "espejo": ESTADO_MOCK.espejo(),
                "telemetria": ESTADO_MOCK.telemetria(), "ts": time.time(), "modo": "mock"}
    drops = telemetry.tabla_drops(INV, REMOTO)
    extras = telemetry.extras_integrador(INV, REMOTO)
    for d in drops:                                      # enriquece cada DROP con el contexto del ataque que lo causo
        clave = ("dst:" if d.get("por") == "destino" else "") + d["ip"]    # asi los guarda el integrador en state.json
        inc = extras["incidentes"].get(clave)
        if inc:
            d.update({k: inc[k] for k in ("firma", "sid", "destino", "mitigacion_ms", "hora", "donde") if inc.get(k) is not None})
    return {"nodos": telemetry.estado_nodos(INV, REMOTO, drops), "drops": drops,
            "alertas": extras["alertas"], "espejo": extras["espejo"],
            "telemetria": telemetry.telemetria(INV, REMOTO), "ts": time.time(), "modo": "real"}


def poller():
    global _ultimo_snapshot
    while True:
        inicio = time.time()
        try:
            snap = _snapshot()
            _ultimo_snapshot = snap
            difundir("snapshot", snap)
        except Exception as e:                       # el poller NUNCA muere: un fallo se reporta y sigue
            difundir("aviso", {"texto": f"error leyendo el laboratorio: {e}"})
        time.sleep(max(0.5, INTERVALO - (time.time() - inicio)))


# -------------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _enviar(self, codigo, cuerpo, tipo="application/json; charset=utf-8"):
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False)
        datos = cuerpo.encode("utf-8") if isinstance(cuerpo, str) else cuerpo
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def _cuerpo_json(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or "{}")
        except (ValueError, OSError):
            return {}

    def do_GET(self):
        ruta = self.path.split("?")[0]
        if ruta in ("/", "/index.html"):
            return self._archivo("index.html", "text/html; charset=utf-8")
        if ruta.startswith("/static/"):
            return self._archivo(ruta[len("/static/"):], None)
        if ruta == "/api/topologia":
            return self._enviar(200, {"topologia": inventory.TOPOLOGIA, "perfiles": attacks.catalogo(),
                                      "hosts": inventory.hosts_atacantes(INV),
                                      "destino_por_defecto": INV.get("destino_por_defecto", ""),
                                      "modo": "mock" if MOCK else "real"})
        if ruta == "/api/snapshot":
            return self._enviar(200, _ultimo_snapshot or _snapshot())
        if ruta == "/api/pruebas":
            return self._enviar(200, {"pruebas": pruebas.catalogo(), "resultados": _resultados, "en_curso": _tarea["nombre"]})
        if ruta == "/api/reglas":
            return self._enviar(200, vista_reglas())
        if ruta == "/api/integrador":
            return self._enviar(200, vista_integrador())
        if ruta == "/api/sesiones":
            return self._enviar(200, vista_sesiones())
        if ruta == "/events":
            return self._sse()
        if ruta == "/salud":
            return self._enviar(200, {"ok": True, "modo": "mock" if MOCK else "real"})
        self._enviar(404, {"error": "no encontrado"})

    def do_POST(self):
        ruta = self.path.split("?")[0]
        cuerpo = self._cuerpo_json()
        if ruta == "/api/ataque/lanzar":
            ok, msg = lanzar_ataque(cuerpo.get("origen", ""), cuerpo.get("perfil", ""),
                                    cuerpo.get("destino", "") or INV.get("destino_por_defecto", ""))
            return self._enviar(200 if ok else 400, {"ok": ok, "mensaje": msg})
        if ruta == "/api/ataque/detener":
            ok, msg = detener_ataque(cuerpo.get("origen", ""))
            return self._enviar(200 if ok else 400, {"ok": ok, "mensaje": msg})
        if ruta in ("/api/prueba/lanzar", "/api/prueba/detener", "/api/recuperar"):
            if ruta == "/api/prueba/lanzar":
                ok, msg = lanzar_prueba(cuerpo.get("clave", ""))
            elif ruta == "/api/prueba/detener":
                ok, msg = detener_prueba()
            else:
                ok, msg = recuperar_laboratorio()
            return self._enviar(200 if ok else 400, {"ok": ok, "mensaje": msg})
        if ruta == "/api/desbloquear":
            ok, msg = desbloquear(cuerpo.get("ip", ""))
            return self._enviar(200 if ok else 400, {"ok": ok, "mensaje": msg})
        self._enviar(404, {"error": "no encontrado"})

    def _archivo(self, nombre, tipo):
        ruta = os.path.normpath(os.path.join(STATIC, nombre))
        if not ruta.startswith(STATIC) or not os.path.isfile(ruta):
            return self._enviar(404, {"error": "no encontrado"})
        if tipo is None:
            tipo = {".css": "text/css", ".js": "application/javascript", ".html": "text/html; charset=utf-8",
                    ".svg": "image/svg+xml"}.get(os.path.splitext(ruta)[1], "application/octet-stream")
        with open(ruta, "rb") as f:
            self._enviar(200, f.read(), tipo)

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = queue.Queue(maxsize=1000)
        with _lock:
            _clientes.append(q)
        if _ultimo_snapshot:
            q.put_nowait(f"event: snapshot\ndata: {json.dumps(_ultimo_snapshot, ensure_ascii=False)}\n\n")
        try:
            while True:
                try:
                    msg = q.get(timeout=15)
                except queue.Empty:
                    msg = ": keep-alive\n\n"
                self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with _lock:
                if q in _clientes:
                    _clientes.remove(q)


def main():
    threading.Thread(target=poller, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PUERTO), Handler)
    modo = "MOCK (simulado, sin tocar ninguna VM)" if MOCK else "REAL (conectando al laboratorio por SSH/ONOS)"
    print(f"War Room de R5 · modo {modo}")
    print(f"Abre  http://localhost:{PUERTO}/   (Ctrl+C para apagarlo)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
