# War Room de R5

Una sola página web (tema claro, tipo SOC) para operar el laboratorio de 14 VM sin malabarear terminales SSH:
ves la **topología viva**, el estado de los **controladores y sensores**, los **DROPs** en los switches, y lanzas
**ataques controlados** desde los hosts del laboratorio con un botón (y los paras con otro).

Corre **fuera de las VM** (en tu laptop o un nodo de monitoreo), así no consume CPU/RAM del slice. Habla con el
laboratorio solo por SSH, ONOS REST y las métricas `:9108`. **Sin dependencias**: biblioteca estándar de Python y
un navegador. Nada de npm ni build.

## Lo primero: pruébalo en MOCK (sin tocar ninguna VM)

```bash
cd ~/proyecto-sdn
MOCK_MODE=1 python3 apps/warroom/server.py
```

Abre `http://localhost:8800/`. Todo está simulado: nodos UP, un ataque genera DROPs crecientes y salida en la
consola, las métricas se mueven. Sirve para ver y ensayar la interfaz completa antes de conectarla al laboratorio.

## Conectarlo al laboratorio real (slice de 14 VM)

**Dónde corre.** El modo real necesita alcanzar por red *todas* las VMs, y en este slice la red del atacante
(`10.20.11.x`) y la de gestión (`192.168.201.x`) solo se ven juntas desde **`switch-borde`** (es el nodo que ya usan el
tablero y las mediciones para hacer SSH a los sensores). Por eso el modo real se corre **en `switch-borde`**, y abres el
navegador desde tu laptop contra la IP de `switch-borde`. (Si tu laptop llega directo a `192.168.201.x`, puedes correrlo
ahí; compruébalo con el prevuelo del paso 2.)

El inventario real de este slice ya viene listo en `config/inventory.slice14.json` (IPs de los sensores, `switch-borde`,
`vm-atacante`, `server`, ONOS y exporters). El War Room lo usa solo si no existe un `config/inventory.json` tuyo, así
que **no tienes que copiar ni editar nada**. Las VMs sin IP de gestión (`sw-core-1/2`, `sw-acc-1/2`, `h1-profesor`,
`h2-alumno`) saldrán DOWN hasta que les pongas su IP; un switch con DROPs activos sale ALERT igual.

**En `switch-borde`:**

1. Trae lo último y prepara las claves (NO van en el repo). El acceso a los sensores es por contraseña, como el
   tablero, así que necesitas `sshpass`:
   ```bash
   cd ~/proyecto-sdn-redesign && git pull      # en switch-borde el codigo de arch-v2 esta en esta carpeta
   sudo apt-get install -y sshpass          # si falta
   export R5_PASS='la-clave-de-ubuntu'      # sudo/SSH remoto (docker exec, r5ctl, nmap, hping3...)
   export ONOS_PASS='la-clave-de-onos'      # ONOS REST (/cluster); por defecto del lab suele ser "rocks"
   ```

2. Chequea el alcance antes de arrancar (dice qué verás en verde y qué en rojo, sin tocar nada):
   ```bash
   python3 apps/warroom/prevuelo.py
   ```

3. Arranca:
   ```bash
   python3 apps/warroom/server.py
   ```

4. Desde tu **laptop**, abre `http://<IP de switch-borde>:8800/` (el server escucha en `0.0.0.0`). Si entras por SSH a
   `switch-borde` en `10.20.11.14`, esa es la IP.

Para usar otras IPs (p. ej. completar las de los cores/hosts, o correrlo en otra máquina), copia
`config/inventory.slice14.json` a `config/inventory.json` y edítalo: tu `inventory.json` tiene prioridad y está en
`.gitignore`, así que no se sube.

## Los 4 módulos

1. **Mapa de topología en vivo** — los 14 nodos en la posición del diagrama. Verde = UP, rojo = DOWN, ámbar
   parpadeando = ALERT (switch con DROPs activos / objetivo bajo ataque). Clic en un nodo abre un panel con su
   detalle (contenedores, métricas, DROPs de ese switch).
2. **Lanzador de ataques (1 clic)** — eliges VM origen (`vm-atacante`/`h1-profesor`/`h2-alumno`), IP destino y perfil
   (Nmap, SYN flood, sqlmap, ICMP). Botón rojo **STOP / KILL** que mata el proceso en la VM origen (`pkill`).
   Consola en vivo debajo con el `stdout` del ataque, línea por línea.
3. **Monitor de DROPs** — tabla en vivo (IP bloqueada, switch, prioridad, paquetes descartados), leída de
   `r5ctl bloqueos` en un sensor (el mismo origen que usa el tablero de R5, con los nombres amigables de switch).
4. **Salud y telemetría** — estado del clúster ONOS (`/cluster`), contenedores de cada sensor (`docker ps`) y
   métricas del `r5-exporter` (`:9108/metrics`): alertas por minuto, paquetes capturados, tiempo de bloqueo.

## Pruebas del plan y vistas en vivo

- **Pruebas R5 / R4** (panel izquierdo): las 15 y 7 pruebas del plan, cada una desde su VM, con los scripts de
  `apps/ids/herramientas/pruebas_attacks` copiados antes de lanzar. Al terminar lee el log del integrador y da el
  veredicto (firma esperada, otra firma o sin bloqueo). La 11 a la 15 necesitan la lista negra de destinos en los
  sensores y la 15 además `MAX_BLOQUEOS=1`.
- **Recuperar laboratorio:** quita los DROP de R5 y las reglas 45000 de h1/h2, y vuelve a autenticarlos.
- **Vistas del centro:** reglas de cada switch (ONOS), log del integrador de ambos sensores y sesiones 802.1X.

## Pantalla

- **Izquierda:** lanzador de ataques, clúster ONOS y sensores.
- **Mapa:** los nodos se arrastran (la posición queda guardada en el navegador), la rueda hace zoom y arrastrar el fondo
  desplaza. «Ajustar vista» encuadra todo y «Restablecer posiciones» vuelve al diagrama original.
- **Abajo:** tabla de DROPs con «Quitar» por IP, «Quitar todos» y exportar a Markdown; a la derecha consola, alertas e historial.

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
cd apps/warroom && python3 -m pytest tests -q
```

## Estructura

```
apps/warroom/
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
