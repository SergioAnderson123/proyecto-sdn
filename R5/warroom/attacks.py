"""Catalogo de ataques controlados del War Room. Un solo lugar define cada perfil: la UI lo lista, ssh_manager
construye el comando real y mock_data simula su salida. Asi nunca se desincronizan.

SEGURIDAD: todos los perfiles son ACOTADOS por defecto (un numero fijo de paquetes / puertos), nunca un `--flood`
sin limite que pueda tumbar el laboratorio. El boton STOP del War Room es el respaldo: mata el proceso en la VM
origen. El destino se valida aparte (inventory.destino_permitido): solo IP del laboratorio.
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
        "nombre": "SYN Flood (controlado)",
        "descripcion": "2000 SYN al puerto 8101, acotado (NO --flood). Dispara la firma de inundacion SYN.",
        "herramienta": "hping3",
        "patron": "hping3",
        "construir": lambda dst: f"sudo hping3 -S -p 8101 -i u1000 -c 2000 {dst}",
    },
    "sqlmap": {
        "nombre": "SQL Injection (sqlmap)",
        "descripcion": "sqlmap en modo batch contra el parametro id del servicio web. Dispara la firma de sqlmap.",
        "herramienta": "sqlmap",
        "patron": "sqlmap",
        "construir": lambda dst: f"sqlmap -u 'http://{dst}/?id=1' --batch --flush-session --crawl=0",
    },
    "icmp": {
        "nombre": "ICMP Flood (controlado)",
        "descripcion": "1000 paquetes ICMP acotados (NO --flood).",
        "herramienta": "hping3",
        "patron": "hping3",
        "construir": lambda dst: f"sudo hping3 -1 -i u1000 -c 1000 {dst}",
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
