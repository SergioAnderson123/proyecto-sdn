# War Room de R5

Una sola página web (oscura, tipo SOC) para operar el laboratorio de 14 VM sin malabarear terminales SSH:
ves la **topología viva**, el estado de los **controladores y sensores**, los **DROPs** en los switches, y lanzas
**ataques controlados** desde los hosts del laboratorio con un botón (y los paras con otro).

Corre **fuera de las VM** (en tu laptop o un nodo de monitoreo), así no consume CPU/RAM del slice. Habla con el
laboratorio solo por SSH, ONOS REST y las métricas `:9108`. **Sin dependencias**: biblioteca estándar de Python y
un navegador. Nada de npm ni build.

## Lo primero: pruébalo en MOCK (sin tocar ninguna VM)

```bash
cd ~/proyecto-sdn
MOCK_MODE=1 python3 R5/warroom/server.py
```

Abre `http://localhost:8800/`. Todo está simulado: nodos UP, un ataque genera DROPs crecientes y salida en la
consola, las métricas se mueven. Sirve para ver y ensayar la interfaz completa antes de conectarla al laboratorio.

## Conectarlo al laboratorio real

1. Copia el inventario y rellénalo con las IP de gestión reales y tu llave SSH:
   ```bash
   cp R5/warroom/config/inventory.example.json R5/warroom/config/inventory.json
   # edita config/inventory.json: ssh.llave_privada, las IP de cada VM, onos.urls, exporters
   ```
   Los **nombres de las VM no se cambian** (son los del diagrama oficial: `sw-edge`, `node-ctrl-1/2/3`,
   `node-sec-1/2`, `sw-core-1/2`, `sw-acc-1/2`, `host-jhon`, `host-bob`, `host-alice`, `server`). Las VM sin IP de
   gestión en el inventario salen como DOWN (no hay cómo comprobarlas), es normal hasta que las completes.

2. Exporta las dos contraseñas (NO van en el repo):
   ```bash
   export R5_PASS='la-clave-de-ubuntu'   # para el sudo remoto (docker exec, nmap, hping3...)
   export ONOS_PASS='la-clave-de-onos'   # para ONOS REST (/cluster)
   ```
   Si usas contraseña SSH en vez de llave, deja `ssh.llave_privada` en `null` e instala `sshpass` (como el resto
   de herramientas de R5).

3. Arranca:
   ```bash
   python3 R5/warroom/server.py
   ```

## Los 4 módulos

1. **Mapa de topología en vivo** — los 14 nodos en la posición del diagrama. Verde = UP, rojo = DOWN, ámbar
   parpadeando = ALERT (switch con DROPs activos / objetivo bajo ataque). Clic en un nodo abre un panel con su
   detalle (contenedores, métricas, DROPs de ese switch).
2. **Lanzador de ataques (1 clic)** — eliges VM origen (`host-jhon`/`host-bob`/`host-alice`), IP destino y perfil
   (Nmap, SYN flood, sqlmap, ICMP). Botón rojo **STOP / KILL** que mata el proceso en la VM origen (`pkill`).
   Consola en vivo debajo con el `stdout` del ataque, línea por línea.
3. **Monitor de DROPs** — tabla en vivo (IP bloqueada, switch, prioridad, paquetes descartados), leída de
   `r5ctl bloqueos` en un sensor (el mismo origen que usa el tablero de R5, con los nombres amigables de switch).
4. **Salud y telemetría** — estado del clúster ONOS (`/cluster`), contenedores de cada sensor (`docker ps`) y
   métricas del `r5-exporter` (`:9108/metrics`): alertas por minuto, paquetes capturados, tiempo de bloqueo.

## Seguridad

- **Ataques acotados.** Ningún perfil usa `--flood` sin límite: todos envían un número fijo de paquetes/puertos,
  para no tumbar el laboratorio. El botón STOP es el respaldo.
- **Solo el laboratorio.** El destino de un ataque se valida contra `redes_laboratorio` del inventario: la
  herramienta no puede apuntar fuera del slice por error.
- **Las contraseñas nunca se guardan ni se imprimen.** `R5_PASS` y `ONOS_PASS` se leen del entorno; el `sudo`
  remoto recibe la clave por stdin, nunca como argumento (no queda en `ps` ni en logs).
- **Solo lee el laboratorio**, salvo las dos acciones explícitas que tú disparas: lanzar y parar un ataque.

## Variables de entorno

| Variable | Por defecto | Qué hace |
|---|---|---|
| `MOCK_MODE` | `0` | `1` = todo simulado, sin tocar ninguna VM |
| `R5_WARROOM_PUERTO` | `8800` | Puerto donde escucha la página |
| `R5_PASS` | — | Contraseña de `ubuntu` para el sudo remoto (modo real) |
| `ONOS_PASS` | — | Password de ONOS REST (modo real) |

## Pruebas

Sin VM, red ni navegador (inventario, validación de destino, catálogo de ataques, datos mock, lanzador):

```bash
cd R5/warroom && python3 -m pytest tests -q
```

## Estructura

```
R5/warroom/
  server.py            HTTP + SSE + acciones (orquesta todo)
  inventory.py         carga config/inventory.json + el grafo fijo de la topología (posiciones y enlaces)
  attacks.py           catálogo de perfiles de ataque (un solo lugar: UI, comando real y mock)
  ssh_manager.py       ejecución remota por SSH + lanzar/parar ataque (modo real)
  telemetry.py         ONOS REST, scraping Prometheus y DROPs (modo real)
  mock_data.py         estado simulado para MOCK_MODE
  static/              index.html + style.css + app.js (la página, sin frameworks)
  config/              inventory.example.json (plantilla; copiar a inventory.json)
  tests/               pruebas stdlib
```
