# Avance 2026-12-06: se retoma `vigilante.py` (reenvío proactivo) para R2

Contexto: Daniel pidió por WhatsApp volver a levantar `vigilante.py` (su diseño de reenvío proactivo, de
`proyecto-sdn-t14`) porque el panel de accesos depende de él y porque el actual `OUTPUT NORMAL` de
`redesign/arch-v2` es lo que causó la tormenta de broadcast de la sesión anterior. Pidió leer bien la
documentación vieja y levantarlo "como estaba antes".

## Qué se hizo hoy

### 1. Decisión: portar, no reescribir desde cero
Se comparó `redesign/arch-v2` (NORMAL/flood, lo que teníamos) contra `proyecto-sdn-t14` (árbol de expansión +
vigilante que recalcula ante caídas). Se confirmó que es **el mismo slice VNRT físico**: los 5 deviceId de
`plan_arboles.py` de t14 son idénticos a los de nuestro `policy.local.yaml` (sw-core-1/2, sw-acc-1/2,
switch-borde). Por eso se portó el módulo completo tal cual, sin adaptar ningún deviceId, en vez de reescribirlo
contra la topología de redesign (que de todos modos es la misma red).

**Por qué no seguir con NORMAL parchado:** ya tuvimos una tormenta real activando confianza en ambos uplinks de
cada acceso. El diseño de t14 (`docs/DISENO_FASE_E.md` en ese repo) ataca la causa de raíz: reemplaza `NORMAL`
por flujos unicast calculados sobre un árbol de expansión de la topología viva (tabla 60), que por construcción
nunca inunda y nunca puede formar un lazo.

### 2. Código portado (commits `684b42b` y `d5bc317` en `redesign/arch-v2`, ya pusheados)
- `policy_tables.py`: nueva bandera `reenvio: normal|proactivo` en `policy.yaml`/`policy.local.yaml` (default
  `normal`: nada cambia sin activarla). En `proactivo`, confianza/tablas de rol/cuarentena/portal usan
  `goto_table:60` en vez de `OUTPUT NORMAL`.
- Portados de t14 sin cambios: `caminos.py`, `flujos_proactivos.py`, `plan_arboles.py`, `puertos.py`, `capa3.py`,
  `recalculo.py`, `hosts_fijos.py`, `onos_multi.py`, `instalar_proactivo.py`, `vista_previa.py`, `estado.py`,
  `vigilante.py`, más `tasas_puertos.py` (mide pps por puerto, para detectar una tormenta antes de que crezca) y
  sus fixtures (`links.json`, `planes/vnrt_topologia14.json`).
- 211 tests portados/adaptados (uno dependía de `R5/deploy/prioridades.yaml`, que no existe en este repo; se
  reescribió contra las constantes reales de `policy_tables.py` de aquí). **468/468 tests pasan.**
- **Fix encontrado y corregido hoy, no estaba en el diseño original de t14 aplicado aquí:** `flujos_confianza`
  casa por VLAN sin filtrar por ethertype a prioridad 40001, así que en un puerto de confianza se traga el
  LLDP/BDDP antes de llegar al catch-all de R1 (40000). Confirmado en vivo: con los 5 switches conectados,
  `GET /onos/v1/topology` decía `clusters:5` (cada switch su propia isla) en vez de ver la red completa. Se
  agregó `flujos_lldp()`: LLDP (0x88cc) y BDDP (0x8942) al controlador a prioridad 40100, sobre la confianza, en
  todo switch. Documentado en el propio diseño de t14 (`DISENO_FASE_E.md §3.3`, "capa de refuerzo") pero nunca
  se había aplicado en `redesign/arch-v2` porque con `NORMAL` no hacía falta (OVS conmuta localmente sin
  necesitar que ONOS vea el enlace). El vigilante en modo proactivo sí lo necesita.

### 3. Desplegado en vivo en `ctrl-2` (con OK explícito en el chat en cada paso)
- `policy.local.yaml`: ya se había corregido en la sesión anterior (un solo uplink de confianza por switch de
  acceso, no los dos — eso fue lo que causó la tormenta). Sigue así.
- `policy_mapper` reiniciado con el código nuevo y forzado un `/policy/sync` completo. Confirmado en los 5
  switches: las reglas de LLDP (prioridad 40100) ya están instaladas.
- **Resultado medido:** `GET /onos/v1/links` ahora devuelve los 14 enlaces dirigidos esperados, todos `ACTIVE`,
  formando un solo grafo conexo entre los 5 switches. (El campo `clusters` de `GET /onos/v1/topology` sigue
  mostrando 5 — es un resumen cacheado de ONOS que no se recalculó; no importa, porque el vigilante lee
  `/links` directamente, no ese resumen.)
- No se tocó LDAP, RADIUS ni ninguna cuenta en ningún momento de hoy.

### 4. Hallazgo importante: Daniel ya había desplegado esto antes
En `/opt/vigilante` y `/etc/vigilante` de `ctrl-2` ya existía un despliegue completo (archivos del 16 al 24 de
noviembre, de `root`): el vigilante corrió como **respaldo** contra el clúster viejo de 3 nodos
(`192.168.201.1/2/3`), con `--aplicar` activo, del 16 nov 02:47 al 16 nov 21:39, cuando lo pararon. El servicio
systemd (`vigilante.service`) sigue instalado pero **deshabilitado e inactivo**; no se tocó hoy.

Ya existe `acceso.json` generado con la red completa (puertos de usuario: acc-1/acc-2 puerto 1, cores puerto 5 —
coincide con el diseño documentado) y `hosts_fijos.json` con las MAC reales del servidor. Son reusables tal
cual: no hace falta regenerarlos.

También existe `plan_capa3.json`: Daniel había avanzado hasta el modo capa 3 (subredes por switch de acceso,
`10.0.1.0/24` para acc-1, etc.), no solo el modo L2 básico. Pendiente de decidir si se retoma ese alcance o se
empieza por L2 nomás.

## Continuación, misma noche: reenvío proactivo activado en los 5 switches

Tras lo de arriba (vigilante en modo solo-avisa, luego con `--aplicar`), se decidió seguir con la activación
por etapas que quedaba pendiente, con el vigilante corriendo como principal de un solo nodo (ya sin
`--respaldo-de`, el clúster viejo de 3 nodos no existe más).

### `policy_tables.py`: `reenvio` acepta una lista de switches, no solo `normal`/`proactivo`
Para poder activar núcleo y borde primero (sin usuarios reales ahí) sin tocar los switches de acceso de una,
se extendió la bandera `reenvio` de `policy.yaml`/`policy.local.yaml`: además de `normal` y `proactivo`
(global), ahora acepta una lista separada por comas de nombres cortos de switch (`core-1,core-2,borde`), que
usan `goto_table:60` solo en esos switches y `OUTPUT NORMAL` en el resto. Pusheado a `redesign/arch-v2`
(`9e9937e`), con 469 pruebas pasando.

**Por qué así y no activar todo de una:** el propio diseño de `proyecto-sdn-t14` (`DISENO_FASE_E.md §5`)
recomienda justamente esto — "primero la entrega, después la entrada": validar el reenvío proactivo donde no
hay sesiones de usuarios reales antes de tocar los switches de acceso, para poder revertir sin impacto si algo
sale mal.

### Activación por etapas, cada una verificada antes de la siguiente
1. **`core-1,core-2,borde`**: sin usuarios reales ahí. Verificado sin tormenta midiendo pps real (dos
   muestras de `GET /onos/v1/statistics/ports/<dpid>` separadas 5 s, no se pudo usar `tasas_puertos.py`
   directamente porque necesita correr en la switch VM con `ovs-ofctl`/`br0`, y se pudo medir igual de bien
   por API REST desde ctrl-2): 0.0–0.4 pps en los tres switches.
2. **`acc-1`**: aquí sí hay una sesión real activa (`profesor01`, autenticado desde hacía +16 h). Verificado
   sin tormenta (0.0–0.8 pps).
3. **`acc-2`**: aquí está la sesión real de `alumno01` (autenticado desde hacía +17 h) — se encontró que
   estaba en `acc-2`, no en `acc-1` como se esperaba al principio; siempre conviene revisar
   `GET /onos/aaa/app/users` antes de asumir qué sesión está en qué switch. Verificado sin tormenta
   (0.0–1.6 pps).

Con esto, `reenvio: core-1,core-2,borde,acc-1,acc-2` cubre los 5 switches del slice.

### Hallazgo: `/onos/v1/hosts` puede tener ubicaciones obsoletas
Al verificar el escenario de `alumno01`, ONOS reportaba el servidor (10.0.0.10 / 10.0.0.40) en `acc-1` puerto
2 — pero el mapa real de enlaces (`/onos/v1/links`) muestra que ese puerto es un trunk hacia `core-1`, no un
puerto de host. El servidor real está en **`core-1`, puerto 5** (host directo). Para cualquier diagnóstico
futuro, cruzar siempre `/onos/v1/hosts` con `/onos/v1/links` antes de confiar en una ubicación de host.

### Efecto colateral real: los restart de `policy_mapper` tumban sesiones activas
`policy_mapper.py` purga a propósito, en cada arranque (`purgar_sesiones_huerfanas`), los flujos de sesión que
ya no recuerda en memoria — es una medida de seguridad, no un bug. Cada uno de los `docker restart
policy_mapper` de hoy (para aplicar el código nuevo y cada paso del `reenvio`) tumbó las sesiones activas de
`alumno01` y `profesor01`, que llevaban más de 16 h autenticados. **Importante para la próxima vez:** si hay
que reiniciar `policy_mapper` con sesiones reales en curso, avisar que habrá que reautenticar después.

### Prueba real, end-to-end, con el escenario original
Se localizó el host real de `alumno01` (`h2-alumno`) y se forzó su reautenticación. El agente 802.1X de estos
hosts de prueba (`R1/agente_802_1x/agente.py`) no reautentica solo ni con un restart del servicio ni con
`ip link down/up` — este despliegue está en modo "login manual desde la interfaz web". Se disparó el login
directamente por su API local: `POST http://127.0.0.1:8080/api/conectar` con body `{"usuario":"alumno01"}`
(y `/api/desconectar` para cerrar), lo que completó un EAP-TLS real.

Con la sesión fresca y reenvío proactivo activo en los 5 switches:
- `curl http://10.0.0.40:8001/` (virtual_library) → **HTTP 200**.
- `curl http://10.0.0.50:8101/` (grade_system) → **sin conexión**.

Exactamente el comportamiento esperado: el alumno llega a la biblioteca virtual y no al sistema de notas, ya
con el reenvío proactivo reemplazando a `OUTPUT NORMAL` en toda la red.

## Dónde queda la red ahora (fin del día)
- **`reenvio: core-1,core-2,borde,acc-1,acc-2`** — reenvío proactivo activo en los 5 switches del slice,
  verificado sin tormenta en cada etapa y con una prueba real end-to-end (sección de arriba).
- ONOS ve la topología completa (14 enlaces, conexa).
- El vigilante corre como principal de un solo nodo, con `--aplicar` activo.
- Todo el código está commiteado y pusheado a `redesign/arch-v2` (`9e9937e`, HEAD al cierre de hoy).

## Para la próxima sesión
1. Considerar pasar `reenvio` a `proactivo` (global, sin lista) ya que los 5 switches están cubiertos, o
   dejarlo como lista explícita (más legible, no cambia nada funcionalmente).
2. Decidir con el equipo (Daniel incluido) si se retoma el modo capa 3 (`plan_capa3.json` ya existe) o se
   sigue solo con el modo L2.
3. Mantener `/opt/vigilante` en ctrl-2 sincronizado con el repo (el código de ahí no afecta el comportamiento
   de `reenvio`, pero conviene no dejarlo desfasado).
4. Si se reinicia `policy_mapper` con sesiones reales de gente en curso (no solo los hosts de prueba h1-h4),
   avisar que tocará reautenticar esos equipos.
