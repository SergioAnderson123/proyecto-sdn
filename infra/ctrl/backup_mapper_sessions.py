#!/usr/bin/env python3
"""Prepara el estado inicial protegido para desplegar el mapper con recuperación de sesiones.

Ejecutar en ctrl-2 antes de recrear policy_mapper. No modifica ONOS ni los flujos.
"""
import base64
import json
import os
import shutil
import tempfile
from datetime import datetime
import urllib.request


MAPPER = "http://127.0.0.1:5000/sessions"
ONOS = "http://127.0.0.1:8181/onos/v1/flows"
STATE_DIR = "/var/lib/sdn-policy-mapper"
STATE_FILE = os.path.join(STATE_DIR, "sessions.json")


def get_json(url, auth=None):
    request = urllib.request.Request(url)
    if auth:
        token = base64.b64encode((auth[0] + ":" + auth[1]).encode()).decode()
        request.add_header("Authorization", "Basic " + token)
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.load(response)


def main():
    current = get_json(MAPPER).get("sessions", {})
    onos_flows = get_json(ONOS, ("onos", "rocks")).get("flows", [])
    by_id = {(str(f.get("deviceId")), str(f.get("id"))): f for f in onos_flows}
    sessions = []

    for mac, item in current.items():
        if item.get("base") is not None:
            raise SystemExit("Hay una sesión elevada con base; respaldo detenido para no perder su estado anidado.")
        session = {
            "username": item["username"], "mac": mac.lower(), "dpid": item["dpid"],
            "port": str(item["port"]), "vlan": int(item["vlan"]), "rol": item["rol"],
            "flow_id": str(item["flow_id"]), "metodo": item.get("metodo", "802.1X"),
            "expira": item.get("expira"), "base": None,
            "excepcion_flow_ids": list(item.get("excepcion_flow_ids", [])),
        }
        flow = by_id.get((session["dpid"], session["flow_id"]))
        if not flow or flow.get("state") != "ADDED" or int(flow.get("tableId", -1)) != 0 or int(flow.get("priority", -1)) != 40001:
            raise SystemExit(f"El flujo principal de {mac} no está ADDED; no se creó el respaldo.")
        criteria = flow.get("selector", {}).get("criteria", [])
        match_mac = next((str(c.get("mac", "")).lower() for c in criteria if c.get("type") == "ETH_SRC"), "")
        match_port = next((str(c.get("port", "")) for c in criteria if c.get("type") == "IN_PORT"), "")
        instructions = flow.get("treatment", {}).get("instructions", [])
        vlan = next((int(i["vlanId"]) for i in instructions if i.get("subtype") == "VLAN_ID"), None)
        table = next((int(i["tableId"]) for i in instructions if i.get("type") == "TABLE"), None)
        if match_mac != session["mac"] or match_port != session["port"] or vlan != session["vlan"] or table != session["vlan"]:
            raise SystemExit(f"El flujo de {mac} no coincide con MAC/puerto/VLAN de la sesión; respaldo detenido.")
        sessions.append(session)

    actual_ids = {
        (str(f.get("deviceId")), str(f.get("id")))
        for f in onos_flows
        if int(f.get("tableId", -1)) == 0 and int(f.get("priority", -1)) == 40001
        and any(c.get("type") == "ETH_SRC" for c in f.get("selector", {}).get("criteria", []))
    }
    esperado_ids = {(s["dpid"], s["flow_id"]) for s in sessions}
    if actual_ids != esperado_ids:
        raise SystemExit("Los flujos de sesión de ONOS no coinciden exactamente con /sessions; no se creó el respaldo.")
    if get_json(MAPPER).get("sessions", {}) != current:
        raise SystemExit("Las sesiones cambiaron durante el respaldo; repítelo en un momento estable.")

    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    os.chmod(STATE_DIR, 0o700)
    if os.path.exists(STATE_FILE):
        backup = STATE_FILE + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(STATE_FILE, backup)
        os.chmod(backup, 0o600)
    fd, temporary = tempfile.mkstemp(prefix=".sessions-", dir=STATE_DIR, text=True)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump({"version": 1, "sessions": sessions}, output, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, STATE_FILE)
        os.chmod(STATE_FILE, 0o600)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print(f"Respaldo verificado: {len(sessions)} sesiones; archivo protegido {STATE_FILE}")


if __name__ == "__main__":
    main()
