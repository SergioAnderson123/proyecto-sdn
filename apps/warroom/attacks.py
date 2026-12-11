"""Catalogo de ataques controlados del War Room. Un solo lugar define cada perfil: la UI lo lista, ssh_manager
construye el comando real y mock_data simula su salida. Asi nunca se desincronizan.

SEGURIDAD: todos los perfiles son ACOTADOS (un numero fijo de paquetes / puertos, o un `timeout` en segundos),
nunca un `--flood` sin ningun limite que pueda tumbar el laboratorio. El boton STOP del War Room es el respaldo:
mata el proceso en la VM origen. El destino se valida aparte (inventory.destino_permitido): solo IP del laboratorio.

Excepcion: "icmp" usa `--flood` (maxima velocidad, para reproducir la medicion del 09/12 de R5: ~99,9% bloqueado)
pero acotado con `timeout 30` como respaldo del boton STOP, igual que el script icmp_flood.sh usado para medirlo
(fuera del repo, no es parte del War Room).
"""

# clave -> {nombre, descripcion, patron (para pkill), construir(destino) -> comando remoto}
# `patron` es lo que STOP usa con pkill -f: debe identificar al proceso de ESTE ataque sin matar otra cosa.
PERFILES = {
    "nmap": {
        "nombre": "Nmap Port Scan (SYN)",
        "descripcion": "Escaneo SYN de los primeros 300 puertos. Dispara la firma de escaneo de Suricata.",
        "herramienta": "nmap",
        "patron": "nmap",
        "construir": lambda dst: f"sudo nmap -Pn -sS -T4 --min-rate 300 -p 1-300 {dst}",
    },
    "syn": {
        "nombre": "SYN Flood externo (controlado)",
        "descripcion": "2000 SYN al puerto 8101, acotado (NO --flood). Desde vm-atacante. Desde h1/h2 el switch lo descarta: usar el interno.",
        "herramienta": "hping3",
        "patron": "hping3",
        "construir": lambda dst: f"sudo hping3 -S -p 8101 -i u1000 -c 2000 {dst}",
    },
    "syn_interno": {
        "nombre": "SYN Flood interno h1/h2 (puerto 8001)",
        "descripcion": "Para h1/h2 (rol Alumno): pon como destino 10.0.0.40. 2000 SYN al 8001, acotado. Es lo unico que su switch deja pasar.",
        "herramienta": "hping3",
        "patron": "hping3",
        "construir": lambda dst: f"sudo hping3 -S -p 8001 -i u2500 -c 2000 {dst}",
    },
    "sqlmap": {
        "nombre": "SQL Injection (sqlmap)",
        "descripcion": "Requiere sqlmap en la VM origen (hoy NO esta en vm-atacante). Contra el parametro id del servicio del puerto 8001.",
        "herramienta": "sqlmap",
        "patron": "sqlmap",
        "construir": lambda dst: f"sqlmap -u 'http://{dst}:8001/?id=1' --batch --flush-session --crawl=0",
    },
    "icmp": {
        "nombre": "ICMP Flood (--flood, 30 s)",
        "descripcion": "Maxima velocidad (miles de paquetes/s), acotado por tiempo (30 s). Dispara la firma de "
                       "inundacion ICMP perimetral (9000004); es la misma prueba con la que se midio ~99,9% bloqueado.",
        "herramienta": "hping3",
        "patron": "hping3",
        "construir": lambda dst: f"sudo timeout 30 hping3 -1 -d 32 --flood {dst}",
    },
}


def catalogo():
    """Lo que la UI necesita para pintar el selector (sin las funciones, que no son serializables)."""
    return [{"clave": k, "nombre": v["nombre"], "descripcion": v["descripcion"], "herramienta": v["herramienta"]}
            for k, v in PERFILES.items()]


def comando(clave, destino):
    """Comando remoto del perfil `clave` contra `destino`. Lanza KeyError si el perfil no existe."""
    return PERFILES[clave]["construir"](destino)


def patron(clave):
    """El patron que STOP pasa a pkill -f para matar ESTE ataque en la VM origen."""
    return PERFILES[clave]["patron"]
