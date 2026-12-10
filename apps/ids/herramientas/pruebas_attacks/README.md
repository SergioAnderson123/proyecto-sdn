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
| `syn_flood.py --modo flood` | **vm-atacante o h1/h2** | Sirve desde los dos; ver la sección de abajo |
| `c2_simulado.py` | **server** | Las reglas de C2 exigen tráfico `HOME_NET -> EXTERNAL_NET`; solo `server` tiene esa salida |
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

En limpio: **todo lo que pide la rúbrica para R4 (DDoS en la intranet) con usuarios reales se reduce al SYN
flood sobre el puerto permitido.** Es una limitación real de la arquitectura (R2 filtra antes de que R5/el IDS
vean nada), y vale la pena decirlo así en la presentación: no es que falte una prueba, es que R1/R2 ya bloquean
esos ataques un paso antes de que lleguen a probarse.

## Uso rápido

```bash
# en vm-atacante
sudo python3 icmp_flood.py --destino 10.0.0.10
sudo python3 udp_flood.py --destino 10.0.0.40 --puerto 8001
sudo python3 syn_flood.py --destino 10.0.0.10 --puerto 2222 --modo scan
sudo python3 ddos_distribuido.py --destino 10.0.0.40 --puerto 8001 --origenes 20
sudo python3 escaneos_sigilosos.py --destino 10.0.0.10 --modo xmas
python3 eicar_server.py --puerto 8099 &

# en server
python3 c2_simulado.py --modo dns
sudo python3 c2_simulado.py --modo http --destino 203.0.113.103
curl -s http://203.0.113.103:8099/ -o /dev/null   # dispara el EICAR (sid 9000052)

# para parar cualquiera que haya quedado corriendo
bash parar_todo.sh
```

Después de cualquier prueba que haya bloqueado una IP o MAC: `deploy/vnrt/inspeccion/desbloquear.sh <mac>`
(lista negra 45000) y, si h1/h2 perdieron la sesión, vuelve a autenticarlos antes de la siguiente prueba.

## Lo que ya existía antes de esta carpeta

`apps/ids/herramientas/trafico_mixto.py` ya cubre escaneo SYN/FIN/NULL/Xmas, SYN flood y sqlmap, mezclados con
tráfico normal (para medir falsos positivos). Estos scripts son más simples y puntuales: uno por tipo, pensados
para disparar una regla concreta y comprobarla, no para medir una mezcla.
