#!/usr/bin/env python3
"""SDN-LAB-RUNNER: orquestador liviano de pruebas R5/R4, para correr DESDE TU PC (no dentro de ninguna VM).

Automatiza lo que hemos estado haciendo a mano toda la sesión: toma una foto de "antes" (alertas de Suricata +
paquetes bloqueados en el switch), lanza el ataque acotado (con timeout, nunca --flood sin límite) por SSH en
vm-atacante, espera unos segundos y toma la foto de "después". Imprime el delta y lo guarda en JSON.

No usa tmux ni paneles en vivo (se recortó a propósito para tenerlo listo hoy): la salida es secuencial, igual de
informativa, mucho más simple de depurar. Reutiliza el mismo `ssh usuario@alias` que ya usas manualmente: necesita
que esos alias (switch-borde, node-sec-1, node-sec-2, vm-atacante, server) ya resuelvan y no pidan contraseña
interactiva (clave ya autorizada), igual que cuando los usas a mano.

Uso:
    python3 apps/ids/herramientas/sdn_lab_runner.py status
    python3 apps/ids/herramientas/sdn_lab_runner.py test r5-icmp
    python3 apps/ids/herramientas/sdn_lab_runner.py test r5-udp
    python3 apps/ids/herramientas/sdn_lab_runner.py test r5-syn
    python3 apps/ids/herramientas/sdn_lab_runner.py report

Variables de entorno: SSH_USER (ubuntu), RESULTADOS_DIR (./resultados-lab).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

SSH_USER = os.environ.get("SSH_USER", "ubuntu")
RESULTADOS_DIR = os.environ.get("RESULTADOS_DIR", "resultados-lab")

HOSTS = {
    "borde": "switch-borde",
    "sensor1": "node-sec-1",
    "sensor2": "node-sec-2",
    "atacante": "vm-atacante",
    "server": "server",
}

# Cada escenario ya trae su propio limite (timeout/count): nunca un flood sin cota.
ESCENARIOS = {
    "r5-icmp": {
        "descripcion": "ICMP Flood perimetral (ATK-04)",
        "sid": 9000004, "prioridad_drop": 42000, "switch_drop": "borde", "sensor": "sensor1",
        "comando_ataque": "timeout 30 hping3 -1 --flood -d 1400 203.0.113.101",
        "espera_post_seg": 5,
    },
    "r5-udp": {
        "descripcion": "UDP Flood perimetral (ATK-03)",
        "sid": 9000005, "prioridad_drop": 42000, "switch_drop": "borde", "sensor": "sensor1",
        "comando_ataque": "timeout 30 hping3 -2 --flood -p 8101 203.0.113.101",
        "espera_post_seg": 5,
    },
    "r5-syn": {
        "descripcion": "TCP SYN Flood perimetral (ATK-02)",
        "sid": 9000003, "prioridad_drop": 42000, "switch_drop": "borde", "sensor": "sensor1",
        "comando_ataque": "timeout 30 hping3 -S -p 8101 --flood 203.0.113.101",
        "espera_post_seg": 5,
    },
}


# ---------------------------------------------------------------- SSH (reutiliza el cliente y los alias ya en uso)
def ssh(alias, comando, timeout=60):
    """Corre `comando` en HOSTS[alias] vía el ssh ya configurado en este PC. Devuelve (ok, stdout, stderr)."""
    host = HOSTS[alias]
    try:
        r = subprocess.run(["ssh", f"{SSH_USER}@{host}", comando], capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return False, "", f"timeout tras {timeout}s"
    except FileNotFoundError:
        sys.exit("error: no se encontró el comando 'ssh' en este PC")


# ---------------------------------------------------------------- lógica pura de parseo (se prueba aparte, sin red)
def contar_ocurrencias(texto, patron):
    """Cuenta líneas que matchean `patron` en `texto` (p.ej. salida de grep -c ya trae el número en una línea)."""
    m = re.search(r"(\d+)", texto.strip())
    return int(m.group(1)) if m else 0


def extraer_n_packets(texto, prioridad):
    """De la salida de `ovs-ofctl dump-flows`, suma n_packets de las líneas con priority=<prioridad>."""
    total = 0
    for linea in texto.splitlines():
        if f"priority={prioridad}," not in linea and f"priority={prioridad} " not in linea:
            continue
        m = re.search(r"n_packets=(\d+)", linea)
        if m:
            total += int(m.group(1))
    return total


# ---------------------------------------------------------------- snapshot antes/después
def snapshot(esc):
    ok1, out1, err1 = ssh(esc["sensor"],
                           f"sudo docker exec r5-suricata sh -c \"grep -c '\\\"signature_id\\\":{esc['sid']}' "
                           f"/var/log/suricata/eve-alerts.json || true\"")
    alertas = contar_ocurrencias(out1, "") if ok1 else None
    ok2, out2, err2 = ssh(esc["switch_drop"], "sudo ovs-ofctl -O OpenFlow13 dump-flows br0")
    paquetes = extraer_n_packets(out2, esc["prioridad_drop"]) if ok2 else None
    if not ok1:
        print(f"  AVISO: no se pudo contar alertas en {esc['sensor']}: {err1.strip()}", file=sys.stderr)
    if not ok2:
        print(f"  AVISO: no se pudo leer flujos en {esc['switch_drop']}: {err2.strip()}", file=sys.stderr)
    return {"alertas_sid": alertas, "paquetes_drop": paquetes}


def cmd_test(nombre):
    esc = ESCENARIOS.get(nombre)
    if not esc:
        sys.exit(f"error: escenario desconocido '{nombre}'. Opciones: {', '.join(ESCENARIOS)}")
    print(f"=== {nombre}: {esc['descripcion']} ===")
    print("[1/4] Foto ANTES (alertas + paquetes bloqueados)...")
    antes = snapshot(esc)
    print(f"      alertas sid:{esc['sid']}={antes['alertas_sid']}  paquetes DROP(prio={esc['prioridad_drop']})={antes['paquetes_drop']}")

    print(f"[2/4] Lanzando ataque en {HOSTS['atacante']} (acotado, {esc['comando_ataque']})...")
    t0 = time.time()
    ok, out, err = ssh("atacante", esc["comando_ataque"], timeout=90)
    duracion = time.time() - t0
    if not ok:
        print(f"  AVISO: el comando de ataque terminó con error (puede ser normal si hping3 no distingue código de salida): {err.strip()}")

    print(f"[3/4] Esperando {esc['espera_post_seg']}s para que Suricata/ONOS reaccionen...")
    time.sleep(esc["espera_post_seg"])

    print("[4/4] Foto DESPUÉS...")
    despues = snapshot(esc)
    print(f"      alertas sid:{esc['sid']}={despues['alertas_sid']}  paquetes DROP(prio={esc['prioridad_drop']})={despues['paquetes_drop']}")

    delta_alertas = (despues["alertas_sid"] - antes["alertas_sid"]) if None not in (antes["alertas_sid"], despues["alertas_sid"]) else None
    delta_paquetes = (despues["paquetes_drop"] - antes["paquetes_drop"]) if None not in (antes["paquetes_drop"], despues["paquetes_drop"]) else None

    resultado = {
        "escenario": nombre, "descripcion": esc["descripcion"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "duracion_ataque_seg": round(duracion, 1),
        "antes": antes, "despues": despues,
        "delta_alertas": delta_alertas, "delta_paquetes_bloqueados": delta_paquetes,
    }
    print(f"\nRESULTADO: +{delta_alertas} alerta(s) sid:{esc['sid']}, +{delta_paquetes} paquete(s) bloqueados por la regla DROP.")

    os.makedirs(RESULTADOS_DIR, exist_ok=True)
    ruta = os.path.join(RESULTADOS_DIR, f"{nombre}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    with open(ruta, "w", encoding="utf8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    print(f"Guardado en {ruta}")


def cmd_status():
    print("Comprobando conectividad SSH y servicios clave...")
    for alias, host in HOSTS.items():
        ok, out, err = ssh(alias, "echo ok", timeout=10)
        print(f"  {host:16s} {'OK' if ok else 'FALLA: ' + err.strip()[:60]}")
    for alias in ("sensor1", "sensor2"):
        ok, out, err = ssh(alias, "sudo docker ps --format '{{.Names}} {{.Status}}' | grep r5-", timeout=15)
        print(f"  contenedores {HOSTS[alias]}: {out.strip() if ok else 'FALLA: ' + err.strip()[:60]}")


def cmd_report():
    if not os.path.isdir(RESULTADOS_DIR):
        print(f"No hay resultados todavía en {RESULTADOS_DIR}/")
        return
    archivos = sorted(f for f in os.listdir(RESULTADOS_DIR) if f.endswith(".json"))
    if not archivos:
        print(f"No hay resultados todavía en {RESULTADOS_DIR}/")
        return
    print(f"{'escenario':12s} {'timestamp':26s} {'+alertas':9s} {'+bloqueados':11s}")
    for nombre_archivo in archivos:
        with open(os.path.join(RESULTADOS_DIR, nombre_archivo), encoding="utf8") as f:
            r = json.load(f)
        print(f"{r['escenario']:12s} {r['timestamp']:26s} {str(r['delta_alertas']):9s} {str(r['delta_paquetes_bloqueados']):11s}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="comprueba SSH y contenedores clave en los 5 nodos")
    p_test = sub.add_parser("test", help="corre un escenario de principio a fin")
    p_test.add_argument("nombre", choices=list(ESCENARIOS))
    sub.add_parser("report", help="lista los resultados guardados")
    a = ap.parse_args()
    if a.cmd == "status":
        cmd_status()
    elif a.cmd == "test":
        cmd_test(a.nombre)
    elif a.cmd == "report":
        cmd_report()


if __name__ == "__main__":
    main()
