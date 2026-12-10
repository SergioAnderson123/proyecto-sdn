# Pruebas de ataque para R3/R4/R5 (rúbrica Ex2, TEL354 2026-2)

Un script por cada tipo de prueba que pide la rúbrica de la segunda entrega (criterios R3, R4 y R5). Todos:

- Validan el destino contra las redes del laboratorio antes de mandar nada (`_comun.py`): nunca apuntan afuera.
- Tienen un tope de paquetes (`--count`, con un máximo duro en `_comun.py`): nunca una ráfaga sin fin, igual que
  `icmp_flood.sh`, `trafico_mixto.py` y el resto de `apps/ids/herramientas/`.
- Tienen `--dry-run`: muestran qué mandarían y a qué regla apuntan, sin tocar la red.
- Usan scapy (ya instalado en vm-atacante: `@@HERRAMIENTA scapy si` en la inspección del 10/12).

No inventan nada nuevo: cada uno dispara una firma que **ya existe** en `overlays/r5-ids/local.rules`, la que
escribió el propio equipo para el laboratorio. `MATRIZ_RUBRICA.md` dice qué criterio de la rúbrica prueba cada
uno, qué `sid` espera y en qué VM hay que correrlo.

## Dónde corre cada uno

| Script | VM | Por qué |
|---|---|---|
| `icmp_flood.py`, `udp_flood.py`, `syn_flood.py --modo scan`, `ddos_distribuido.py`, `escaneos_sigilosos.py` | **vm-atacante** | Las reglas que disparan son perimetrales (`EXTERNAL_NET -> HOME_NET`) |
| `syn_flood.py --modo flood`, `http_flood.py`, `slowloris.py`, `ssh_brute_force.py`, `http_reconocimiento.py`, `directory_traversal.py`, `http_exploit_attempts.py` | **vm-atacante o h1/h2** | Sirve desde los dos; contra `10.0.0.40:8001-8003` también pasa el filtro de rol de R2 (ver la sección de abajo) |
| `c2_simulado.py`, `tls_sni.py`, `blacklist_destino.py` | **server** | Las reglas exigen tráfico `HOME_NET -> EXTERNAL_NET`; solo `server` tiene esa salida |
| `eicar_server.py` (servidor) | **vm-atacante** | Hace de sitio "externo" que responde con el archivo de prueba |
| `curl` al EICAR (cliente) | **server** | Igual que el C2: tiene que iniciarlo un host interno |

## Qué NO funciona por R1/R2 (y por qué no es un bug)

h1 y h2 tienen el rol **Alumno**: la tabla de rol de R2 (`overlays/r2-policy/policy.yaml`, tabla 20 del switch de
acceso) solo deja pasar ARP y TCP hacia `10.0.0.40:8001-8003` y el portal. Todo lo demás se descarta **ahí mismo**,
antes de que el espejo lo copie a los sensores. Consecuencia para las pruebas:

- **ICMP y UDP internos no se pueden probar con tráfico real de h1/h2.** `apps/ids/herramientas/pruebas_attacks`
  no trae un `icmp_flood_interno.py` ni `udp_flood_interno.py` a propósito: el paquete nunca llegaría al IDS, así
  que el script solo demostraría que R2 bloquea (que ya es la prueba de R2, no la de R4). Si igual quieres verlo
  fallar, usa `icmp_flood.py --destino 10.0.0.40 --dry-run` para ver el paquete que R2 va a descartar, y
  confírmalo en vivo con `ping` normal (sin privilegios) desde h1/h2 a cualquier IP que no sea `10.0.0.40`.
- **`syn_flood.py --modo flood` contra `10.0.0.40:8001` SÍ pasa** desde h1/h2 (es justo lo que ya probaste con
  R4 el 10/12): es el único tipo de tráfico que su rol deja salir.
- **`syn_flood.py --modo scan` y `escaneos_sigilosos.py` (FIN/NULL/Xmas) desde h1/h2 no llegan a ningún lado**:
  cualquier puerto que no sea 8001-8003 se descarta igual que el ICMP/UDP.
- **`ddos_distribuido.py` no tiene sentido desde h1/h2** (un solo host no puede spoofear varias identidades
  802.1X a la vez); por diseño corre desde vm-atacante, con IP spoofeadas de la propia red externa.
- **`c2_simulado.py` no sirve desde h1/h2**: no tienen ruta a la red externa, solo `server` la tiene.

En limpio: **todo lo que pide la rúbrica para R4 (DDoS en la intranet) con usuarios reales se reduce al tráfico
TCP sobre el puerto permitido** (SYN flood, HTTP GET/POST flood, Slowloris, SSH Brute Force a un puerto de
prueba, HTTP Reconnaissance, Directory Traversal y HTTP Exploit Attempts: todos usan TCP hacia
`10.0.0.40:8001-8003`, así que sí pasan el filtro de R2). Es una limitación real de la arquitectura (R2 filtra
antes de que R5/el IDS vean nada), y vale la pena decirlo así en la presentación: no es que falte una prueba, es
que R1/R2 ya bloquean esos ataques un paso antes de que lleguen a probarse.

## Lo que se agregó el 10/12 (gap analysis contra la lista de la rúbrica)

Revisión completa contra `overlays/r5-ids/local.rules`, `tests/security-test/` (un plan de pruebas offline
anterior, con PCAPs que no se transmiten) y `docs/plan-avance-R5.md`. Lo nuevo:

- **SSH Brute Force** (`ssh_brute_force.py`, sid 9000060): sin sshd real en HOME_NET, se usa el puerto 2222 como
  puerto de prueba. Suricata no ve el contenido (SSH va cifrado); detección por tasa de conexiones, como fail2ban.
- **HTTP Reconnaissance** (`http_reconocimiento.py`, sids 9000061/9000062): rutas típicas de escaneo y
  User-Agent de herramientas conocidas (nikto, gobuster, dirbuster, nmap).
- **Directory Traversal** (`directory_traversal.py`, sid 9000063): `"../"` en la URI.
- **HTTP Exploit Attempts** (`http_exploit_attempts.py`, sids 9000064/9000065): SQLi y XSS genéricos en la URI.
- **Slowloris** (`slowloris.py`, sid 9000066): heurística (conexiones completas + fragmentos de cabecera muy
  chicos repetidos), no DPI exacto; puede marcar tráfico legítimo con payloads chicos, el umbral es alto a propósito.
- **HTTP GET/POST Flood** (`http_flood.py`, sids 9000067/9000068): a diferencia de `syn_flood.py` (solo
  paquetes SYN), esto completa la conexión y repite requests reales — es un vector que el SYN flood no cubre.
- **TLS SNI** (`tls_sni.py`, sid 9000050, la regla ya existía): ClientHello real con `openssl s_client`, sin
  craftear el paquete a mano.
- **Blacklist por destino / C9** (`blacklist_destino.py`, sids 9000053/9000054): lista negra ESTÁTICA de IPs
  maliciosas. A diferencia del resto de R5 (que bloquea por `IPV4_SRC`, al atacante), esto bloquea por
  `IPV4_DST`: nadie llega a ese destino. Implementado en `decidir_destino()`
  (`apps/ids/integrador/integrador.py`); **desactivado por defecto** (hay que fijar la variable de entorno
  `BLACKLIST_DESTINOS=203.0.113.60/32,203.0.113.61/32` en el integrador para que de verdad instale el DROP, no
  solo alerte). Es el hueco C9 del plan de avance de R5 (`docs/plan-avance-R5.md`, pendiente desde antes).
- **Presión TCAM** (`MAX_BLOQUEOS` en `apps/ids/integrador/integrador.py`, 0 = sin límite por defecto): cupo de
  bloqueos simultáneos. Protege de que un DDoS con muchas IPs de origen falsificadas (`ddos_distribuido.py`)
  agote la TCAM del switch a través de la propia reacción de R5 (un DROP por cada IP falsa). No existía ninguna
  defensa para esto; `comparar_estrategias_drop.py` solo mide el costo, no lo limita.

Lo que se decidió **NO** implementar, y por qué (documentarlo cuenta para "rigurosidad del análisis"):
`tests/security-test/Pruebas-seguridad.md` ya había planeado varios de estos ataques (HTTP Reconnaissance,
Directory Traversal, HTTP Exploit Attempts, SSH Brute Force) para correr desde h1/h2, pero sus scripts
(`tests/security-test/scapy-suricata-lab/`) solo generan PCAPs offline: nunca transmiten nada a la red real,
así que no probaban nada en vivo. Esta carpeta sí transmite (contra el laboratorio, acotado).

## Uso rápido

```bash
# en vm-atacante
sudo python3 icmp_flood.py --destino 10.0.0.10
sudo python3 udp_flood.py --destino 10.0.0.40 --puerto 8001
sudo python3 syn_flood.py --destino 10.0.0.10 --puerto 2222 --modo scan
sudo python3 ddos_distribuido.py --destino 10.0.0.40 --puerto 8001 --origenes 20
sudo python3 escaneos_sigilosos.py --destino 10.0.0.10 --modo xmas
python3 eicar_server.py --puerto 8099 &

python3 ssh_brute_force.py --destino 10.0.0.10 --puerto 2222
python3 http_reconocimiento.py --destino 10.0.0.40 --puerto 8001 --modo rutas
python3 directory_traversal.py --destino 10.0.0.40 --puerto 8001
python3 http_exploit_attempts.py --destino 10.0.0.40 --puerto 8001 --modo sqli
python3 slowloris.py --destino 10.0.0.40 --puerto 8001 --conexiones 25 --duracion 20
python3 http_flood.py --destino 10.0.0.40 --puerto 8001 --modo get

# en server
python3 c2_simulado.py --modo dns
sudo python3 c2_simulado.py --modo http --destino 203.0.113.103
python3 tls_sni.py --destino 203.0.113.103 --puerto 443
python3 blacklist_destino.py --destino 203.0.113.60
curl -s http://203.0.113.103:8099/ -o /dev/null   # dispara el EICAR (sid 9000052)

# para parar cualquiera que haya quedado corriendo
bash parar_todo.sh
```

Para que `blacklist_destino.py` de verdad bloquee (no solo alerte), el integrador necesita, además de la regla
de `local.rules`:

```bash
# en el entorno del integrador (docker-compose.yml o systemd del sensor), antes de levantarlo
export BLACKLIST_DESTINOS="203.0.113.60/32,203.0.113.61/32"
```

Y para limitar cuántos bloqueos simultáneos instala R5 (presupuesto de TCAM):

```bash
export MAX_BLOQUEOS=200   # 0 (por defecto) = sin límite, igual que antes
```

Después de cualquier prueba que haya bloqueado una IP o MAC: `deploy/vnrt/inspeccion/desbloquear.sh <mac>`
(lista negra 45000) y, si h1/h2 perdieron la sesión, vuelve a autenticarlos antes de la siguiente prueba.

## Lo que ya existía antes de esta carpeta

`apps/ids/herramientas/trafico_mixto.py` ya cubre escaneo SYN/FIN/NULL/Xmas, SYN flood y sqlmap, mezclados con
tráfico normal (para medir falsos positivos). Estos scripts son más simples y puntuales: uno por tipo, pensados
para disparar una regla concreta y comprobarla, no para medir una mezcla.
