#!/usr/bin/env python3
"""Mide los criterios de la rubrica del Examen 2 (R4 y R5) que no cubren repeticiones.py ni medicion_r5.py.

Se ejecuta en switch-borde, con R5_PASS y ONOS_PASS en el entorno. Usa los modulos del War Room (apps/warroom).

  r4        Repeticiones de los ataques de R4: tasa de deteccion, origen correcto, tiempos y trafico que alcanza a pasar.
  legitimo  Dano colateral (h1 usa el servicio mientras h2 ataca) y a que ritmo de uso normal se bloquearia a alguien.
  latencia  Latencia del servicio vista por un cliente legitimo (para comparar con y sin espejo).
  reglas    Cuanto tardan ONOS y el switch en instalar K reglas de bloqueo (escalabilidad con el numero de atacantes).

    python3 apps/ids/herramientas/medir_rubrica.py r4 -n 5
    python3 apps/ids/herramientas/medir_rubrica.py legitimo
    python3 apps/ids/herramientas/medir_rubrica.py latencia --desde h2-alumno --etiqueta con-espejo
    python3 apps/ids/herramientas/medir_rubrica.py reglas --k 10,100,500
    python3 apps/ids/herramientas/medir_rubrica.py r4 --dry-run          # muestra el plan sin tocar ninguna VM

Cada corrida deja un informe .md y los datos .json en el home. Todo el trafico es acotado y solo del laboratorio.
Los bloqueos que provoca se retiran al terminar (y h1/h2 se vuelven a autenticar).
"""
import argparse
import json
import os
import re
import statistics
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(AQUI, "..", "..", "warroom"))
import inventory  # noqa: E402
import pruebas  # noqa: E402
import runner  # noqa: E402
import ssh_manager  # noqa: E402
import telemetry  # noqa: E402
from medicion_lib import percentil  # noqa: E402
from repeticiones import leer_clave, parsear_bloqueos  # noqa: E402

SERVICIO = "http://10.0.0.40:8001/"
IPS = pruebas.IP_DATOS
POST = ('python3 -c \'import http.client,time\n'
        'for i in range(150):\n'
        '    try:\n'
        '        c=http.client.HTTPConnection("10.0.0.40",8001,timeout=1); c.request("POST","/",body=b"x="+b"a"*64); '
        'c.getresponse().read(); c.close()\n'
        '    except OSError: pass\n'
        '    time.sleep(1/30)\'')
GET = POST.replace('c.request("POST","/",body=b"x="+b"a"*64)', 'c.request("GET","/")')

# nombre: (descripcion, [(vm, comando)], origenes que deben quedar bloqueados)
ESCENARIOS = {
    "syn": ("SYN flood interno (400/s, 5 s)",
            [("h2-alumno", "timeout -s INT 5 hping3 -S -q -i u2500 -p 8001 10.0.0.40")], ["h2-alumno"]),
    "get": ("HTTP GET flood", [("h2-alumno", GET)], ["h2-alumno"]),
    "post": ("HTTP POST flood", [("h2-alumno", POST)], ["h2-alumno"]),
    "ddos": ("DDoS desde h1 y h2 (25/s cada uno)",
             [("h1-profesor", "timeout -s INT 10 hping3 -S -q -i u40000 -p 8001 10.0.0.40"),
              ("h2-alumno", "timeout -s INT 10 hping3 -S -q -i u40000 -p 8001 10.0.0.40")], ["h1-profesor", "h2-alumno"]),
    "externo": ("SYN flood externo (400/s, 5 s)",
                [("vm-atacante", "timeout -s INT 5 hping3 -S -q -i u2500 -p 8001 10.0.0.40")], ["vm-atacante"]),
}


# ------------------------------------------------------------------ funciones puras (se prueban sin laboratorio)
def hping_stats(texto):
    """(enviados, respondidos) de la salida de hping3, o None si no hay estadistica."""
    m = re.search(r"(\d+) packets transmitted, (\d+) packets received", texto or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def resumen(valores):
    """{n, media, p50, p95, min, max} o None si no hay datos."""
    if not valores:
        return None
    return {"n": len(valores), "media": statistics.mean(valores), "p50": percentil(valores, 50),
            "p95": percentil(valores, 95), "min": min(valores), "max": max(valores)}


def fmt(r, dec=1):
    return "-" if not r else " / ".join(f"{r[k]:.{dec}f}" for k in ("media", "p50", "p95", "max"))


def parsear_curl(texto):
    """Lineas 'codigo t_conexion t_total' -> [(codigo, ms_conexion, ms_total)]."""
    filas = []
    for linea in (texto or "").splitlines():
        m = re.match(r"^\s*(\d{3}) ([\d.]+) ([\d.]+)\s*$", linea)
        if m:
            filas.append((int(m.group(1)), float(m.group(2)) * 1000, float(m.group(3)) * 1000))
    return filas


def bucle_curl(n, pausa):
    return (f"for i in $(seq 1 {n}); do curl -s -o /dev/null -m 3 -w '%{{http_code}} %{{time_connect}} %{{time_total}}\\n' "
            f"{SERVICIO}; sleep {pausa}; done")


def resumir_r4(corridas):
    """Resume las repeticiones de un escenario: deteccion, origen correcto, tiempos y fraccion que paso."""
    detectadas = [c for c in corridas if c["bloqueadas"]]
    correctos = sum(1 for c in detectadas for ip in c["bloqueadas"] if ip in c["esperadas"])
    bloqueos = sum(len(c["bloqueadas"]) for c in detectadas)
    return {"n": len(corridas), "detectadas": len(detectadas),
            "origen_correcto": (correctos, bloqueos),
            "deteccion_ms": resumen([c["deteccion_ms"] for c in detectadas]),
            "mitigacion_ms": resumen([c["mitigacion_ms"] for c in detectadas]),
            "paso_pct": resumen([c["paso_pct"] for c in corridas if c.get("paso_pct") is not None])}


# ------------------------------------------------------------------ laboratorio
class Lab:
    def __init__(self, simulado=False):
        self.inv = inventory.cargar_inventario()
        self.simulado = simulado
        self.rem = None if simulado else ssh_manager.Remoto(self.inv)

    def ip(self, vm):
        return self.inv["vms"][vm]["ip"]

    def correr(self, vm, cmd, timeout=90, raiz=True):
        if self.simulado:
            print(f"    [simulado] {vm}: {' '.join(cmd.split())[:150]}")
            return 0, ""
        rc, out = self.rem.correr(self.ip(vm), cmd, timeout=timeout, como_raiz=raiz)
        return rc, out or ""

    def bloqueos(self, desde, ventana_s=90):
        """[(epoch, ip, ms, sensor)] de los integradores a partir de `desde`."""
        res = []
        for sensor in ("node-sec-1", "node-sec-2"):
            _, out = self.correr(sensor, f"docker logs --since {int(ventana_s)}s r5-integrador 2>&1 | grep BLOQUEO; true")
            res += [(ts, ip, ms, sensor) for ts, ip, ms in parsear_bloqueos(out, desde - 1)]
        return sorted(res)

    def recuperar(self, ips):
        """Quita bloqueos, reautentica y comprueba que h1/h2 vuelven a tener sesion."""
        if self.simulado:
            print(f"    [simulado] recuperar {', '.join(ips) or '(nada bloqueado)'}")
            return True
        runner.recuperar(self.inv, self.rem, lambda t: print("    " + t), sorted(ips))
        sesiones = telemetry.sesiones(self.inv) or {}
        faltan = [vm for vm, mac in pruebas.INTERNOS.items() if mac not in sesiones]
        if faltan:
            print(f"  AVISO: sin sesion tras recuperar: {', '.join(faltan)}")
        return not faltan


def lanzar_en_paralelo(lab, pasos):
    """Ejecuta los pasos a la vez. Devuelve {vm: salida} y el instante de inicio mas temprano (reloj del atacante)."""
    salidas = {}

    def uno(vm, cmd):
        _, out = lab.correr(vm, f"echo T0=$(date +%s.%N); {cmd} 2>&1; true", timeout=120)
        salidas[vm] = out

    hilos = [threading.Thread(target=uno, args=p) for p in pasos]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    inicios = [float(m.group(1)) for m in (re.search(r"T0=([\d.]+)", s) for s in salidas.values()) if m]
    return salidas, (min(inicios) if inicios else None)


# ------------------------------------------------------------------ subcomandos
def cmd_r4(lab, a):
    filas, datos = [], {}
    for nombre in a.solo or list(ESCENARIOS):
        desc, pasos, origenes = ESCENARIOS[nombre]
        esperadas = [IPS[vm] for vm in origenes]
        print(f"\n=== {desc} · {a.n} repeticiones ===")
        corridas = []
        for i in range(1, a.n + 1):
            if not lab.recuperar(esperadas):
                print("  se detiene este escenario: un equipo quedo sin sesion")
                break
            time.sleep(0 if lab.simulado else a.pausa)
            salidas, t0 = lanzar_en_paralelo(lab, pasos)
            if lab.simulado:
                break
            if t0 is None:
                print(f"  #{i}: no se obtuvo la hora de inicio: {list(salidas.values())[0][-150:]}")
                continue
            time.sleep(3)
            bl = [b for b in lab.bloqueos(t0) if b[1] in IPS.values()]
            stats = [s for s in (hping_stats(x) for x in salidas.values()) if s]
            c = {"esperadas": esperadas, "bloqueadas": sorted({b[1] for b in bl}),
                 "deteccion_ms": (bl[0][0] - t0) * 1000 if bl else None, "mitigacion_ms": bl[0][2] if bl else None,
                 "paso_pct": 100 * sum(s[1] for s in stats) / sum(s[0] for s in stats) if stats else None}
            corridas.append(c)
            print(f"  #{i}: bloqueadas {c['bloqueadas'] or 'NINGUNA'}"
                  + (f" · detectado y bloqueado en {c['deteccion_ms']:.0f} ms · alerta->DROP {c['mitigacion_ms']:.1f} ms" if bl else "")
                  + (f" · paso {c['paso_pct']:.1f} %" if c["paso_pct"] is not None else ""))
        lab.recuperar(esperadas)
        if corridas:
            r = resumir_r4(corridas)
            datos[nombre] = {"corridas": corridas, "resumen": r}
            filas.append(f"| {desc} | {r['detectadas']}/{r['n']} | {r['origen_correcto'][0]}/{r['origen_correcto'][1]} | "
                         f"{fmt(r['deteccion_ms'], 0)} | {fmt(r['mitigacion_ms'])} | {fmt(r['paso_pct'])} |")
    md = ("| Escenario | Detectados | Origen correcto | Ataque a DROP, ms (media/p50/p95/max) | Alerta a DROP, ms | "
          "Paquetes que pasaron, % |\n|---|---|---|---|---|---|\n" + "\n".join(filas))
    return md, datos


def cmd_legitimo(lab, a):
    datos = {"colateral": {}, "ritmo": []}
    lineas = ["### Dano colateral: h1 usa el servicio mientras h2 ataca", "",
              "| Ataque de h2 | Peticiones de h1 correctas | h1 bloqueado |", "|---|---|---|"]
    for nombre in ("get", "syn"):
        desc, pasos, _ = ESCENARIOS[nombre]
        lab.recuperar([IPS["h1-profesor"], IPS["h2-alumno"]])
        print(f"\n=== Colateral con {desc} ===")
        res = {}
        hilo = threading.Thread(target=lambda: res.update(out=lab.correr("h1-profesor", bucle_curl(60, 0.2), timeout=150, raiz=False)[1]))
        t0 = time.time()
        hilo.start()
        time.sleep(0 if lab.simulado else 3)
        lanzar_en_paralelo(lab, pasos)
        hilo.join()
        if lab.simulado:
            continue
        time.sleep(3)
        peticiones = parsear_curl(res.get("out", ""))
        ok = sum(1 for p in peticiones if p[0] == 200)
        bloqueado = any(b[1] == IPS["h1-profesor"] for b in lab.bloqueos(t0 - 5, 180))
        datos["colateral"][nombre] = {"ok": ok, "total": len(peticiones), "h1_bloqueado": bloqueado}
        print(f"  h1: {ok}/{len(peticiones)} peticiones correctas · h1 bloqueado: {'SI' if bloqueado else 'no'}")
        lineas.append(f"| {desc} | {ok} de {len(peticiones)} | {'si' if bloqueado else 'no'} |")

    lineas += ["", "### Ritmo de uso normal a partir del cual se bloquea", "",
               "| Peticiones por segundo (aprox.) | Correctas | Bloqueado |", "|---|---|---|"]
    print("\n=== Uso normal de h1 a ritmo creciente ===")
    lab.recuperar([IPS["h1-profesor"], IPS["h2-alumno"]])
    for rps in [int(x) for x in a.ritmos.split(",")]:
        n, pausa = rps * 8, round(1.0 / rps, 3)                        # unos 8 s por escalon
        t0 = time.time()
        _, out = lab.correr("h1-profesor", bucle_curl(n, pausa), timeout=200, raiz=False)
        if lab.simulado:
            continue
        time.sleep(3)
        peticiones = parsear_curl(out)
        ok = sum(1 for p in peticiones if p[0] == 200)
        duracion = max(time.time() - t0 - 3, 1)
        real = len(peticiones) / duracion
        firmas = [b for b in lab.bloqueos(t0, 120) if b[1] == IPS["h1-profesor"]]
        datos["ritmo"].append({"pedido": rps, "real": real, "ok": ok, "total": len(peticiones), "bloqueado": bool(firmas)})
        print(f"  {rps}/s pedidas ({real:.1f}/s reales): {ok}/{len(peticiones)} correctas · bloqueado: {'SI' if firmas else 'no'}")
        lineas.append(f"| {real:.1f} | {ok} de {len(peticiones)} | {'si' if firmas else 'no'} |")
        if firmas:
            break
        time.sleep(6)                                                  # que las ventanas de las reglas se vacien
    lab.recuperar([IPS["h1-profesor"], IPS["h2-alumno"]])
    return "\n".join(lineas), datos


def cmd_latencia(lab, a):
    print(f"\n=== Latencia desde {a.desde} · {a.n} peticiones · {a.etiqueta} ===")
    _, out = lab.correr(a.desde, bucle_curl(a.n, 0.2), timeout=a.n * 4 + 30, raiz=False)
    filas = parsear_curl(out)
    ok = [f for f in filas if f[0] == 200]
    con, tot = resumen([f[1] for f in ok]), resumen([f[2] for f in ok])
    print(f"  correctas {len(ok)}/{len(filas)} · conexion ms (media/p50/p95/max) {fmt(con, 2)} · total ms {fmt(tot, 2)}")
    md = ("| Escenario | Cliente | Correctas | Conexion TCP, ms (media/p50/p95/max) | Respuesta completa, ms |\n|---|---|---|---|---|\n"
          f"| {a.etiqueta} | {a.desde} | {len(ok)} de {len(filas)} | {fmt(con, 2)} | {fmt(tot, 2)} |")
    return md, {"etiqueta": a.etiqueta, "desde": a.desde, "conexion": con, "total": tot}


def reglas_de_prueba(k, device, prioridad=100):
    """K reglas DROP hacia direcciones de 198.18.0.0/15 (reservadas para pruebas): no coinciden con ningun trafico real."""
    return [{"priority": prioridad, "isPermanent": True, "deviceId": device, "treatment": {"instructions": []},
             "selector": {"criteria": [{"type": "ETH_TYPE", "ethType": "0x0800"},
                                       {"type": "IPV4_SRC", "ip": f"198.18.{i // 250}.{i % 250 + 1}/32"}]}} for i in range(k)]


APP_MEDICION = "org.campus.medicion"


def onos(lab, metodo, ruta, cuerpo=None, timeout=30):
    import base64
    import urllib.request
    cfg = lab.inv["onos"]
    cred = base64.b64encode(f"{cfg.get('usuario', 'onos')}:{os.environ.get(cfg.get('password_env', 'ONOS_PASS'), '')}".encode()).decode()
    req = urllib.request.Request(cfg["urls"][0] + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo else None,
                                 headers={"Authorization": f"Basic {cred}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def cmd_reglas(lab, a):
    device = lab.inv["vms"][a.switch]["device"]
    filas, datos = [], []
    ks = [min(int(x), 1000) for x in a.k.split(",")]
    print(f"\n=== Instalar K reglas de bloqueo en {a.switch} ===")
    if lab.simulado:
        print(f"    [simulado] POST /flows?appId={APP_MEDICION} con K={ks} y borrado posterior")
        return "", {}
    try:
        for k in ks:
            onos(lab, "DELETE", f"/flows/application/{APP_MEDICION}")
            time.sleep(3)
            t0 = time.time()
            onos(lab, "POST", f"/flows?appId={APP_MEDICION}", {"flows": reglas_de_prueba(k, device)})
            t_post = (time.time() - t0) * 1000
            instaladas, fin = 0, time.time() + 60
            while time.time() < fin and instaladas < k:
                flujos = json.loads(onos(lab, "GET", f"/flows/application/{APP_MEDICION}")).get("flows", [])
                instaladas = sum(1 for f in flujos if f.get("state") == "ADDED")
                if instaladas < k:
                    time.sleep(0.1)
            t_total = time.time() - t0
            print(f"  K={k}: ONOS acepta en {t_post:.0f} ms · {instaladas}/{k} en ADDED a los {t_total:.2f} s")
            filas.append(f"| {k} | {t_post:.0f} | {instaladas} | {t_total:.2f} |")
            datos.append({"k": k, "post_ms": t_post, "added": instaladas, "total_s": t_total})
    finally:
        onos(lab, "DELETE", f"/flows/application/{APP_MEDICION}")
        print("  reglas de prueba borradas")
    md = ("| K reglas | ONOS acepta (ms) | Instaladas | Todas visibles como ADDED (s) |\n|---|---|---|---|\n" + "\n".join(filas)
          + "\n\nONOS actualiza el estado ADDED cada pocos segundos: la ultima columna es una cota superior.")
    return md, datos


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = {n: sub.add_parser(n) for n in ("r4", "legitimo", "latencia", "reglas")}
    for s in p.values():
        s.add_argument("--dry-run", action="store_true", help="muestra los comandos sin tocar ninguna VM")
    p["r4"].add_argument("-n", type=int, default=5, help="repeticiones por escenario")
    p["r4"].add_argument("--solo", choices=list(ESCENARIOS), action="append")
    p["r4"].add_argument("--pausa", type=float, default=6.0)
    p["legitimo"].add_argument("--ritmos", default="2,5,10,20,30,40", help="peticiones por segundo de cada escalon")
    p["latencia"].add_argument("--desde", default="h2-alumno", choices=["h1-profesor", "h2-alumno", "vm-atacante"])
    p["latencia"].add_argument("-n", type=int, default=100)
    p["latencia"].add_argument("--etiqueta", default="con-espejo")
    p["reglas"].add_argument("--k", default="10,100,500")
    p["reglas"].add_argument("--switch", default="sw-acc-2", choices=["switch-borde", "sw-core-1", "sw-core-2", "sw-acc-1", "sw-acc-2"])
    a = ap.parse_args()

    if not a.dry_run:
        os.environ["R5_PASS"] = leer_clave()
        os.environ.setdefault("ONOS_PASS", "rocks")
    lab = Lab(simulado=a.dry_run)
    md, datos = {"r4": cmd_r4, "legitimo": cmd_legitimo, "latencia": cmd_latencia, "reglas": cmd_reglas}[a.cmd](lab, a)
    if not a.dry_run:
        base = os.path.expanduser(f"~/rubrica_{a.cmd}_{time.strftime('%Y%m%d_%H%M%S')}")
        with open(base + ".md", "w", encoding="utf-8") as f:
            f.write(f"## {a.cmd} · {time.strftime('%d/%m/%Y %H:%M')}\n\n{md}\n")
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=1)
        print(f"\n{md}\n\nInforme: {base}.md  ·  datos: {base}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
