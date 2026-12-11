"""Ejecuta una prueba del catalogo (pruebas.py), da el veredicto leyendo el integrador y recupera el laboratorio.

Todo lo que ocurre se va contando por `emitir(linea)`, que el server manda a la consola del navegador. En MOCK no se
toca ninguna VM: se simula la salida y el bloqueo.
"""
import json
import os
import re
import threading
import time

import pruebas
import telemetry

HERRAMIENTAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ids", "herramientas", "pruebas_attacks")
BLOQUEO_RE = re.compile(r"BLOQUEO\D*?(?P<ip>\d{1,3}(?:\.\d{1,3}){3}).*?\((?P<firma>.+)\)\s+flow=.*?lectura->201=(?P<ms>[\d.]+)")


def bloqueos_en(lineas):
    """Lineas del log del integrador -> [{ip, firma, ms}]."""
    unicos = {}                                  # los dos sensores pueden registrar el mismo bloqueo: queda el mas rapido
    for m in (BLOQUEO_RE.search(x) for x in lineas):
        if m:
            b = m.groupdict()
            previo = unicos.get((b["ip"], b["firma"]))
            if not previo or float(b["ms"]) < float(previo["ms"]):
                unicos[(b["ip"], b["firma"])] = b
    return list(unicos.values())


def veredicto(prueba, bloqueos):
    """(ok, texto) comparando lo que bloqueo el integrador con lo que la prueba esperaba."""
    if prueba["esperado"] == "sin_bloqueo":
        if not bloqueos:
            return True, "CORRECTO: no hubo ningun bloqueo, como se esperaba."
        return False, f"INESPERADO: se bloqueo {', '.join(sorted({b['ip'] for b in bloqueos}))}."
    if not bloqueos:
        return False, "SIN BLOQUEO: el integrador no registro ningun DROP nuevo."
    detalle = "; ".join(f"{b['ip']} en {b['ms']} ms ({b['firma']})" for b in bloqueos)
    if any(prueba["firma"].lower() in b["firma"].lower() for b in bloqueos):
        return True, f"CORRECTO: bloqueado {detalle}."
    return False, f"BLOQUEADO POR OTRA FIRMA (se esperaba sid {prueba['sid']}): {detalle}."


class Corrida:
    """Una prueba en curso. Se lanza con ejecutar() en un hilo; detener() la corta."""

    def __init__(self, inv, remoto, prueba, emitir, mock=None):
        self.inv, self.remoto, self.prueba, self.emitir, self.mock = inv, remoto, prueba, emitir, mock
        self.parar = threading.Event()
        self._procesos = []
        self.resultado = None

    def _ip(self, vm):
        return self.inv["vms"][vm]["ip"]

    # ---------------------------------------------------------- preparar
    def _copiar_scripts(self):
        vms = {p["vm"] for p in self.prueba["pasos"] if pruebas.DIR_REMOTO in p["cmd"]}
        for vm in sorted(vms):
            for nombre in self.prueba["archivos"]:
                with open(os.path.join(HERRAMIENTAS, nombre), encoding="utf-8") as f:
                    rc, out = self.remoto.escribir(self._ip(vm), f"{pruebas.DIR_REMOTO}/{nombre}", f.read())
                if rc != 0:
                    raise RuntimeError(f"no pude copiar {nombre} a {vm}: {(out or '').strip()[:200]}")

    # ---------------------------------------------------------- pasos
    def _paso(self, paso):
        vm = paso["vm"]
        self.emitir(f"$ [{vm}] {paso['cmd']}")
        if self.mock:
            for linea in ("(simulado) ejecutando...", "(simulado) listo."):
                if self.parar.wait(0.7):
                    return
                self.emitir(f"[{vm}] {linea}")
            return
        proc = self.remoto.abrir(self._ip(vm), paso["cmd"], como_raiz=paso["raiz"])
        self._procesos.append(proc)
        for linea in proc.stdout:
            self.emitir(f"[{vm}] {linea.rstrip()}")
        proc.wait()

    def _pasos(self):
        hilos, grupo = [], []
        pasos = self.prueba["pasos"]
        for i, paso in enumerate(pasos):
            if self.parar.is_set():
                break
            if paso["fondo"]:
                h = threading.Thread(target=self._paso, args=(paso,), daemon=True)
                h.start()
                hilos.append(h)
                self.parar.wait(0 if self.mock else paso["espera"])
            elif paso["paralelo"]:
                h = threading.Thread(target=self._paso, args=(paso,), daemon=True)
                h.start()
                grupo.append(h)
                if i + 1 == len(pasos) or not pasos[i + 1]["paralelo"]:
                    for g in grupo:
                        g.join(timeout=120)
                    grupo = []
            else:
                self._paso(paso)
                self.parar.wait(0 if self.mock else paso["espera"])
        for h in hilos:
            h.join(timeout=60)

    # ---------------------------------------------------------- ciclo completo
    def ejecutar(self):
        p = self.prueba
        inicio = time.time()
        try:
            self.emitir(f"=== {p['req']} prueba {p['n']}: {p['nombre']} ===")
            if p["aviso"]:
                self.emitir(f"AVISO: {p['aviso']}")
            if not self.mock:
                self._copiar_scripts()
            self._pasos()
            if self.parar.is_set():
                self.emitir("[STOP] prueba detenida por el operador")
                return
            self.emitir("--- leyendo el integrador de los dos sensores ---")
            self.parar.wait(0.5 if self.mock else 5)
            if self.mock:
                bloqueos = self.mock.bloqueos_de_prueba(p, pruebas.origenes(p))
            else:
                todas = []
                logs = telemetry.logs_integrador(self.inv, self.remoto, desde_s=int(time.time() - inicio) + 3)
                for sensor, lineas in logs.items():
                    for linea in lineas:
                        if "BLOQUEO" in linea or "TCAM" in linea:
                            self.emitir(f"[{sensor}] {linea}")
                    todas += lineas
                bloqueos = bloqueos_en(todas)
            ok, texto = veredicto(p, bloqueos)
            self.resultado = {"clave": p["clave"], "ok": ok, "texto": texto}
            self.emitir(f">>> {texto}")
        except (OSError, RuntimeError, KeyError) as e:
            self.emitir(f"ERROR: {e}")
            self.resultado = {"clave": p["clave"], "ok": False, "texto": f"ERROR: {e}"}

    def detener(self):
        self.parar.set()
        if self.mock:
            return
        for paso in self.prueba["pasos"]:
            self.remoto.correr(self._ip(paso["vm"]), f"pkill -f '{paso['patron']}'", timeout=10, como_raiz=True)
        for proc in self._procesos:
            if proc.poll() is None:
                proc.terminate()


# ------------------------------------------------------------------ recuperar el laboratorio
def recuperar(inv, remoto, emitir, ips_bloqueadas, mock=None):
    """Quita los DROP de R5, las reglas por MAC (45000) de h1/h2 y vuelve a autenticar a quien quedo sin sesion."""
    emitir("=== Recuperar el laboratorio ===")
    if mock:
        for ip in ips_bloqueadas:
            mock.desbloquear(ip)
            emitir(f"(simulado) DROP de {ip} retirado")
        mock.sesiones_revocadas.clear()
        emitir(">>> Laboratorio recuperado (simulado).")
        return
    sensores = [v["ip"] for v in inv["vms"].values() if v.get("rol") == "seguridad" and v.get("ip")]
    for ip in ips_bloqueadas:
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", ip):
            continue
        for sensor in sensores:
            remoto.correr(sensor, f"docker exec r5-integrador r5ctl desbloquear {ip}", timeout=15, como_raiz=True)
        emitir(f"DROP de {ip} retirado")

    macs = set(pruebas.INTERNOS.values())
    quitadas = telemetry.borrar_bloqueos_por_mac(inv, macs)
    for mac, device in quitadas:
        emitir(f"quitada la regla 45000 de {mac} en {device}")
    suplantados = telemetry.olvidar_hosts_suplantados(inv, macs)
    for mac in suplantados:
        emitir(f"ONOS olvida la IP suplantada que anuncio {mac}")

    sesiones = telemetry.sesiones(inv) or {}
    con_bloqueo = {mac for mac, _ in quitadas}
    for vm, mac in pruebas.INTERNOS.items():
        if mac in sesiones and mac not in con_bloqueo:
            continue
        ip = inv["vms"].get(vm, {}).get("ip")
        if not ip:
            continue
        emitir(f"{vm}: volviendo a autenticar (802.1X)...")
        remoto.correr(ip, "wpa_cli -p /run/wpa_supplicant -i ens4 reauthenticate", timeout=20, como_raiz=True)
    time.sleep(12)
    sesiones = telemetry.sesiones(inv)
    if sesiones is None:
        emitir("AVISO: el Policy Mapper no respondio; revisa las sesiones a mano.")
        return
    for vm, mac in pruebas.INTERNOS.items():
        s = sesiones.get(mac)
        emitir(f"{vm}: sesion activa ({s.get('username')})" if s else f"AVISO: {vm} sigue SIN sesion")
    emitir(">>> Recuperacion terminada.")
