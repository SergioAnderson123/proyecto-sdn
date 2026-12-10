#!/usr/bin/env python3
"""Convierte la salida de inspeccionar.sh en informe.md: que corre en cada VM, de que rama es, que falta y que sobra.

Se ejecuta en la PC, dentro del repo (con las ramas ya traidas con git fetch):
    python deploy/vnrt/inspeccion/analizar.py salida-AAAAMMDD-HHMMSS.tar.gz
No borra nada: lo que aparece como "candidato a sobrar" es para decidirlo a mano.
"""
import argparse
import collections
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

RAMAS = {"integracion": "origin/integracion/t14-arch-v2", "arch-v2": "origin/redesign/arch-v2",
         "t14": "origin/topologia14-deploy"}

# Lo que deberia estar corriendo (docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md + compose de infra/)
ESPERADO = {
    "node-ctrl-1": {}, "node-ctrl-3": {},
    "node-ctrl-2": {"cont": ["onos", "ldap", "radius", "policy_mapper", "r2-mab-vm"], "unit": ["vigilante-capa3.service"]},
    "server": {"cont": ["virtual_library", "learning_platform", "university_portal", "grade_system", "student_records",
                        "research_database", "print_server", "network_management"],
               "unit": ["r1-portal.service", "panel-red.service"]},
    "h1-profesor": {"unit": ["r1-agente.service", "r1-eapol-bcast.service"]},
    "h2-alumno": {"unit": ["r1-agente.service", "r1-eapol-bcast.service"]},
    "node-sec-1": {"cont": ["r5-suricata", "r5-integrador"]},
    "node-sec-2": {"cont": ["r5-suricata", "r5-integrador"]},
}
OPCIONALES = {"r5-exporter", "r1-superadmin-ns.service", "r1-superadmin-supp.service"}
IDENTIDAD = {"h1-profesor": "alumno01", "h2-alumno": "alumno02"}   # procedimiento VNRT, seccion 5
APPS_ONOS = ["org.onosproject.openflow", "org.opencord.sadis", "org.opencord.aaa", "org.campus.gatewayarp",
             "org.campus.dhcp", "org.campus.meters"]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def manifiestos(repo):
    blobs = collections.defaultdict(dict)       # blob -> {rama: ruta}
    for nombre, ref in RAMAS.items():
        r = git(repo, "ls-tree", "-r", ref)
        if r.returncode:
            sys.exit(f"No encuentro {ref} en {repo}. Haz git fetch.\n{r.stderr}")
        for linea in r.stdout.splitlines():
            meta, ruta = linea.split("\t", 1)
            blobs[meta.split()[2]].setdefault(nombre, ruta)
    return blobs


def origen(blobs, a, b):
    ramas = blobs.get(a) or blobs.get(b)
    if not ramas:
        return "NINGUNA", ""
    return "+".join(ramas), next(iter(ramas.values()))


def estado_commit(repo, sha):
    if git(repo, "cat-file", "-e", sha + "^{commit}").returncode:
        return "commit que no esta en el repo (otro proyecto, o hecho solo en la VM)"
    partes = []
    for nombre, ref in RAMAS.items():
        if git(repo, "merge-base", "--is-ancestor", sha, ref).returncode == 0:
            n = git(repo, "rev-list", "--count", f"{sha}..{ref}").stdout.strip()
            partes.append(f"{nombre}: al dia" if n == "0" else f"{nombre}: {n} commits atras")
    return "; ".join(partes) or "fuera de las tres ramas"


def leer_vm(ruta):
    datos = collections.defaultdict(list)
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        if linea.startswith("@@"):
            tipo, *campos = linea[2:].split("\t")
            datos[tipo].append(campos)
    return datos


def cargar(red, nombre, clave=None):
    try:
        j = json.loads((red / f"{nombre}.json").read_text(encoding="utf-8"))
        return j.get(clave, []) if clave else j
    except (OSError, ValueError, AttributeError):
        return None


def tabla(filas, cabecera):
    if not filas:
        return []
    out = ["| " + " | ".join(cabecera) + " |", "|" + "---|" * len(cabecera)]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in f) + " |" for f in filas]
    return out + [""]


def informe_vm(nombre, v, repo, blobs, problemas):
    def mal(txt):
        problemas.append(f"**{nombre}**: {txt}")

    out = [f"\n## {nombre}", ""]
    if "FIN" not in v:
        mal("la sonda no termino (VM apagada, sin SSH o clave distinta)")
        return out + ["No se pudo inspeccionar."]
    if v.get("DISCO"):
        uso, libre = v["DISCO"][0]
        out.append(f"Disco usado {uso}, libre {libre}.")
        if int(uso.rstrip("%") or 0) >= 85:
            mal(f"disco al {uso}")

    conts = {c[1]: c for c in v.get("CONT", []) if c[0] == "docker"}
    pod = {c[1]: c for c in v.get("CONT", []) if c[0] == "podman"}
    units = {u[1]: u for u in v.get("UNIT", [])}
    esp = ESPERADO.get(nombre, {})
    for c in esp.get("cont", []):
        # en el server los servicios los publica podman; los docker del mismo nombre no cuentan
        x = pod.get(c) if nombre == "server" else conts.get(c)
        if not x or x[2] != "running":
            mal(f"FALTA el contenedor `{c}`" + (f" (estado {x[2]})" if x else ""))
    for u in esp.get("unit", []):
        x = units.get(u)
        if not x or x[2] != "active":
            mal(f"FALTA el servicio `{u}`" + (f" ({x[2]}/{x[3]})" if x else " (no existe)"))
        elif x[3] != "enabled":
            mal(f"`{u}` no arrancara tras un reinicio ({x[3]})")

    sobran = []
    for n, c in list(conts.items()) + list(pod.items()):
        esperado = n in esp.get("cont", []) or n in OPCIONALES
        if nombre == "server" and c[0] == "docker":
            sobran.append(("contenedor docker", n, f"{c[2]}; los servicios los publica podman"))
        elif not esperado:
            sobran.append((f"contenedor {c[0]}", n, c[2]))
            if c[2] == "running":
                mal(f"corre `{n}`, que no esta en el diseno")
    for n, u in units.items():
        if n in esp.get("unit", []) or n in OPCIONALES or n.startswith("container-"):
            continue
        sobran.append(("servicio", n, f"{u[2]}/{u[3]}"))
        if u[2] == "active" and n.startswith(("r1", "r5", "vigilante", "panel")):
            mal(f"servicio `{n}` activo y no esperado aqui")

    if conts or pod:
        out += ["", "**Contenedores**", ""] + tabla([(c[0], c[1], c[2], c[3]) for c in v.get("CONT", [])],
                                                    ["motor", "nombre", "estado", "imagen"])
    if units:
        out += ["**Servicios propios**", ""] + tabla([(u[1], u[2], u[3], u[4]) for u in units.values()],
                                                     ["unidad", "activa", "al arrancar", "ejecuta"])

    # que clon se usa de verdad: el que aparece en montajes, en compose o en los ExecStart
    usos = [m[1] for m in v.get("MONTAJE", [])] + [c[4] for c in v.get("CONT", [])] + [u[4] for u in units.values()]
    filas = []
    for ruta, rama, sha, ultimo, tam in v.get("CLON", []):
        en_uso = any(x == ruta or x.startswith(ruta + "/") for x in usos)
        sucios = [s for s in v.get("SUCIO", []) if s[0] == ruta]
        filas.append((ruta, rama, sha[:7], estado_commit(repo, sha), len(sucios), "si" if en_uso else "no", tam))
    if filas:
        out += ["**Clones de git**", ""] + tabla(filas, ["ruta", "rama", "commit", "frente a las ramas", "sin commit", "en uso", "tamano"])
        if len(filas) > 1:
            mal(f"{len(filas)} clones del repo; usados por servicios: " + (", ".join(f[0] for f in filas if f[5] == "si") or "ninguno"))
        sobran += [("clon", f[0], f"no lo usa ningun servicio ni contenedor ({f[6]})") for f in filas if f[5] == "no"]
    for ruta, st, arch in v.get("SUCIO", []):
        out.append(f"- cambio local en `{ruta}`: `{st.strip()}` {arch}")

    filas, vistos = [], set()
    for a, b, _tam, ruta in v.get("ARCHIVO", []):
        if ruta in vistos:
            continue
        vistos.add(ruta)
        if ruta == "/tmp/.sonda_rules":
            ramas, _ = origen(blobs, a, b)
            out.append(f"Reglas de Suricata cargadas: **{ramas}**.")
            if "arch-v2" not in ramas and "integracion" not in ramas:
                mal(f"las reglas de Suricata no son las de arch-v2 ni integracion ({ramas})")
            continue
        ramas, en_repo = origen(blobs, a, b)
        filas.append((ruta, ramas, en_repo))
    if filas:
        out += ["", "**Archivos fuera de git (de que rama es cada uno)**", ""] + tabla(sorted(filas), ["en la VM", "igual a la rama", "ruta en el repo"])
        usados = [f for f in filas if f[0].startswith(("/opt/", "/usr/local/"))]
        for f in usados:
            if f[1] == "t14":
                mal(f"`{f[0]}` solo existe en topologia14-deploy: puede ser mas nuevo que integracion, comparar antes de reinstalar")

    entradas = [h for h in v.get("HOME", [])]
    if entradas:
        out += ["**/home/ubuntu, /root y /tmp**", ""] + tabla([(h[3], h[0], h[1], h[2]) for h in entradas], ["ruta", "tipo", "tamano", "modificado"])
    if v.get("PROC"):
        out += ["**Procesos**", "", "```"] + [p[0] for p in v["PROC"]] + ["```", ""]
    if v.get("PUERTO"):
        out.append("Puertos en escucha: " + ", ".join(f"{p[0]} ({p[1] if len(p) > 1 else '?'})" for p in v["PUERTO"]))
    for c in v.get("CRON", []):
        out.append(f"- cron de {c[0]}: `{c[1]}`")
    if sobran:
        out += ["", "**Candidatos a sobrar (confirmar antes de borrar)**", ""] + tabla(sobran, ["tipo", "nombre", "por que"])

    # comprobaciones por rol
    for br, ctl, modo, conectado, dpid in v.get("OVS", []):
        if "192.168.201.2:" not in ctl or "true" not in conectado:
            mal(f"{br}: controlador `{ctl.strip() or 'ninguno'}` conectado={conectado.strip() or 'no'}")
        for otro in ("192.168.201.1:", "192.168.201.3:"):
            if otro in ctl:
                mal(f"{br} aun apunta a {otro[:-1]} (el cluster se abandono)")
    for br, total, normal, e1, e2, drop in v.get("OVSFLUJOS", []):
        out.append(f"Flujos en {br}: {total} (NORMAL {normal}; espejo 41000 {e1}, canario 41001 {e2}; bloqueos 42000 {drop}).")
        if int(normal):
            mal(f"{normal} flujos con NORMAL en {br}")
        if nombre in ("switch-borde", "sw-core-1", "sw-core-2") and not int(e1):
            mal("R4/R5 sin espejo completo hacia los sensores (0 reglas 41000)")
    for s, cod in v.get("SERVICIO", []):
        if cod == "000":
            mal(f"el servicio {s} no responde")
    for k, estado in v.get("CLAVE", []):
        out.append(f"Clave {k}: {estado}.")
        if estado == "vacia" and k != "R5_TOKEN":   # /sessions/revoke no pide clave
            mal(f"clave `{k}` vacia")
    if nombre == "node-ctrl-2" and v.get("MAB") and "healthy" not in v["MAB"][0][0]:
        mal(f"fallback MAB (r2-mab-vm): {v['MAB'][0][0] or 'no existe'}")
    if nombre.startswith("node-sec"):
        reglas = [r[0] for r in v.get("REGLA_R4", [])]
        if not reglas:
            mal("R4: no estan las reglas de flood interno (sid 9000020/9000021)")
        elif not all(re.search(r"count 30\b", r) for r in reglas):
            mal("R4: umbrales viejos en las reglas de flood interno (falta el commit bc7323a)")
    if v.get("AGENTE"):
        out.append(f"Agente 802.1X: `{v['AGENTE'][0][0]}`")
        sup = [p[0] for p in v.get("PROC", []) if "wpa_supplicant" in p[0] and " -u -s" not in p[0] and " -i sa0 " not in p[0]
               and " sudo " not in p[0]]
        if len(sup) > 1:
            mal(f"{len(sup)} wpa_supplicant a la vez (cruzan el EAP)")
    for h, si in v.get("HERRAMIENTA", []):
        if si == "no":
            out.append(f"- falta la herramienta {h}")
    return out


def informe_red(red, vms, problemas):
    out = ["\n## Red: ONOS y Policy Mapper", ""]
    devs = cargar(red, "devices", "devices")
    if devs is None:
        problemas.append("**ONOS**: no respondio en ctrl-2")
        return out + ["ONOS no respondio."]
    arriba = sum(1 for d in devs if d.get("available"))
    enlaces = sum(1 for e in cargar(red, "links", "links") or [] if e.get("state") == "ACTIVE")
    apps = {a["name"]: a["state"] for a in cargar(red, "apps", "applications") or []}
    flujos = [f for d in [cargar(red, "flows", "flows") or []] for f in d]
    por_app = collections.Counter((f.get("appId"), f.get("state")) for f in flujos)
    out.append(f"Switches {arriba}/5, enlaces activos {enlaces}/14.")
    if arriba != 5 or enlaces != 14:
        problemas.append(f"**ONOS**: {arriba}/5 switches y {enlaces}/14 enlaces")
    for a in APPS_ONOS:
        out.append(f"- app {a}: {apps.get(a, 'no instalada')}")
        if apps.get(a) != "ACTIVE":
            problemas.append(f"**ONOS**: app {a} {apps.get(a, 'no instalada')}")
    if apps.get("org.onosproject.dhcp") == "ACTIVE" and apps.get("org.campus.dhcp") == "ACTIVE":
        problemas.append("**ONOS**: dos servidores DHCP activos a la vez")
    out += [""] + tabla([(a, s, n) for (a, s), n in sorted(por_app.items(), key=str)], ["appId", "estado", "flujos"])
    pendientes = sum(n for (_, s), n in por_app.items() if s != "ADDED")
    if pendientes:
        problemas.append(f"**ONOS**: {pendientes} flujos que no estan ADDED")

    ses = cargar(red, "mapper_sessions", "sessions")
    out.append("\n### R1: sesiones activas")
    if ses is None:
        problemas.append("**Policy Mapper**: no respondio /sessions")
    else:
        out += tabla([(m, s.get("username"), s.get("dpid"), s.get("port"), s.get("role", s.get("vlan"))) for m, s in ses.items()],
                     ["MAC", "usuario", "switch", "puerto", "rol"]) or ["Ninguna sesion."]
        if not ses:
            problemas.append("**R1/R2**: no hay ninguna sesion 802.1X; sin sesion el host queda en cuarentena (tampoco se puede probar R4)")

    out.append("\n### Identidades: LDAP frente a la MAC real de cada host")
    ldap = {l[0]: l[1:] for l in vms.get("node-ctrl-2", {}).get("LDAP", [])}
    out += tabla([(u, *v) for u, v in ldap.items()], ["uid", "MAC en LDAP", "switch", "puerto"]) or ["Sin datos de LDAP."]
    for host, uid in IDENTIDAD.items():
        macs = [n[1].lower() for n in vms.get(host, {}).get("NIC", []) if n[0] == "ens4"]
        if macs and uid in ldap and ldap[uid][0].lower() != macs[0]:
            problemas.append(f"**R1**: {uid} deberia estar en {host} ({macs[0]}) pero LDAP dice {ldap[uid][0] or 'vacio'}")

    m = red / "matriz.txt"
    if m.exists():
        filas = [l.split("\t")[1:] for l in m.read_text(encoding="utf-8").splitlines() if l.startswith("@@MATRIZ")]
        out += ["\n### R2: matriz probada (compararla con el rol de la sesion de cada host)", ""] + tabla(filas, ["host", "IP", "puerto", "resultado"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("salida", help="salida-*.tar.gz o la carpeta ya descomprimida")
    ap.add_argument("--repo", default=Path(__file__).resolve().parents[3], type=Path)
    ap.add_argument("--informe", default="informe.md", type=Path)
    a = ap.parse_args()
    carpeta = Path(a.salida)
    if carpeta.is_file():
        tmp = Path(tempfile.mkdtemp())
        with tarfile.open(carpeta) as t:
            t.extractall(tmp, filter="data")
        carpeta = next(tmp.iterdir())
    blobs = manifiestos(a.repo)
    vms = {f.stem: leer_vm(f) for f in sorted((carpeta / "vm").glob("*.txt"))}
    if not vms:
        sys.exit(f"No hay archivos en {carpeta / 'vm'}")
    problemas = []
    cuerpo = informe_red(carpeta / "red", vms, problemas)
    for nombre, v in vms.items():
        cuerpo += informe_vm(nombre, v, a.repo, blobs, problemas)
    cabecera = [f"# Inspeccion del slice ({carpeta.name})", "", "Ramas comparadas: " + ", ".join(
        f"{n} `{git(a.repo, 'rev-parse', '--short', r).stdout.strip()}`" for n, r in RAMAS.items()), "",
        f"## Problemas encontrados ({len(problemas)})", ""] + [f"- {p}" for p in problemas]
    a.informe.write_text("\n".join(cabecera + cuerpo) + "\n", encoding="utf-8")
    print(f"{a.informe.resolve()}  ({len(problemas)} problemas, {len(vms)} VM)")


if __name__ == "__main__":
    main()
