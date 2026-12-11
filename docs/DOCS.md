# Arquitectura SDN Campus — Grupo 4 (TEL354, PUCP 2026-2)

> **Este es el mapa.** Si aterrizas en el repo y no sabes por dónde empezar, quédate aquí. Este archivo condensa la topología, el modelo de despliegue y la ubicación de cada especificación técnica. No sustituye el detalle de `01-arquitectura/`, `02-despliegue/`, `03-estado/`, pero sí es la hoja de ruta única para navegar el repositorio sin perderse.

---

## 1. La topología física: 14 VMs en VNRT ([topologia.drawio](./04-referencia/topologia.drawio))

![topo](./04-referencia/topology.jpeg)

La red vive en dos planos que **no se tocan**: gestión (rojo, `192.168.201.0/24`) y datos (enlaces OVS entre switches, `10.0.0.0/16`). El gateway de gestión es `sw-edge` (`.254`); el acceso externo entra por `10.20.11.14` con DNAT a puertos SSH distintos por VM.

| Bloque | Hostname real / Nombre VNRT | IP gestión | Puerto SSH (DNAT) | Qué hace |
|--------|----------------------------|------------|-------------------|----------|
| **Borde** | `switch-borde` / `sw-edge` | `.254` (gateway) | 22 | NAT, DNAT, OVS |
| **Control** | `node-ctrl-1/2/3` | `.1 / .2 / .3` | 5801 / 5802 / 5803 | ONOS cluster (3), LDAP, RADIUS, Policy Mapper |
| **Core** | `sw-core-1/2` | `.13 / .14` | 5813 / 5814 | OVS, LAG entre cores, SPAN a sensores |
| **Acceso** | `sw-acc-1/2` | `.12 / .11` | 5812 / 5811 | OVS, uplinks a core, hosts finales |
| **Seguridad** | `node-sec-1/2` | `.31 / .32` | 5831 / 5832 | Suricata + integrador R5 |
| **Extremos** | `h1-profesor`/`host-bob`, `h2-alumno`/`host-alice`, `server` | `.21 / .22 / .23` | 5821 / 5822 / 5823 | Hosts, portal, servicios campus |
| **Atacante** | `vm-atacante` / `host-jhon` | DHCP pública (ens3) | 5824 (pendiente) | Origen de ataques R5 |

> **Ojo con los nombres:** en VNRT verás `host-bob`, `host-alice`, `host-jhon`; en el inventario y SSH son `h1-profesor`, `h2-alumno`, `vm-atacante`. No son intercambiables.

**Referencia visual:** abre [`topology.jpeg`](topology.jpeg) o edita [`topologia.drawio`](topologia.drawio). La matriz completa de IPs, MACs, puertos e interfaces está en [`tabla-ip-puertos.pdf`](tabla-ip-puertos.pdf).

---

## 2. Modelo de despliegue: `infra/` — un compose por rol

La filosofía es simple: **un docker-compose por rol de VM**, idéntico en todas las instancias de ese rol. La identidad (IP, peers, tokens, qué sensores espejan) sale de `.env` y `topologia.yaml` en tiempo de despliegue. Cero duplicación.

| Directorio | Compose | Servicios | Montajes clave (`apps/` + `overlays/`) | Cómo se levanta |
|------------|---------|-----------|----------------------------------------|-----------------|
| [`infra/ctrl/`](../../infra/ctrl/) | `compose.yml` | `onos`, `ldap`, `policy_mapper`, `radius` | [`apps/onos/policy_mapper`](../../apps/onos/policy_mapper/) → `/app:ro`<br>[`overlays/r2-policy/`](../01-arquitectura/) → `/r2_policy:ro`<br>[`overlays/r1-ldap/ldif/`](../01-arquitectura/) → LDAP bootstrap | `./up.sh` levanta los 3 nodos (ctrl-1/2/3). LDAP multi-master, ONOS Raft, sesiones Policy Mapper vía etcd. |
| [`infra/ids/`](../../infra/ids/) | `compose.yml` | `suricata`, `integrador`, `exporter` (profile `monitoring`), `espejo` (profile `setup`) | [`apps/ids/integrador/`](../../apps/ids/integrador/) → `/opt/r5/codigo:ro`<br>[`overlays/r5-ids/local.rules`](../01-arquitectura/) → Suricata<br>[`infra/ids/topologia.yaml`](../../infra/ids/topologia.yaml) → runtime | `./up.sh` lee `.env` + `topologia.yaml`, configura NIC espejo, instala SPAN en los cores. Un compose por sensor (sec-1/sec-2). |
| [`infra/monitoring/`](../../infra/monitoring/) | `compose.yml` | `prometheus`, `grafana` | Scraptea `exporter:9108` de cada sensor (definido en `topologia.yaml`) | Centralizado, fuera de los sensores. |
| [`infra/core/`](../../infra/core/) | `compose.yml` | OVS en contenedor (lab) | — | Equivalente de laboratorio a `sw-core-*` de VNRT. |
| [`infra/server/`](../../infra/server/) | `docker-compose.yml` | 8 contenedores `httpd` | [`infra/server/*/index.html`](../../infra/server/) | Servicios estáticos (biblioteca, portal, notas, etc.). |

> **Regla de oro:** un compose por rol. `.env` + `topologia.yaml` son la **única** diferencia entre instancias.

---

## 3. Código (`apps/`) y política (`overlays/`) — la separación que importa

El Policy Mapper es el cerebro compartido entre R1 y R2. Su código vive en [`apps/onos/policy_mapper/`](../../apps/onos/policy_mapper/); la política de R2 (tablas, roles, excepciones, vigilante) vive en [`overlays/r2-policy/`](../01-arquitectura/) y se monta **solo lectura** en `/r2_policy`. Así cambias política sin tocar el código.

| Capa | Ubicación | Qué contiene | Quién lo consume |
|------|-----------|--------------|------------------|
| **Código R1/R2** | [`apps/onos/policy_mapper/`](../../apps/onos/policy_mapper/) | FastAPI: sesiones, portal, ascenso, Session Manager, eventos | `infra/ctrl/policy_mapper` (`/app:ro`) |
| **RADIUS** | [`apps/radius/raddb/`](../../apps/radius/raddb/) | Config FreeRADIUS + certs EAP-TLS | `infra/ctrl/radius` (copiado en build) |
| **Código R5** | [`apps/ids/integrador/`](../../apps/ids/integrador/) | `integrador.py`, `topologia.py`, `r5ctl.py`, `espejo.py`, `exporter.py` | `infra/ids/integrador` + `exporter` |
| **War Room** | [`apps/warroom/`](../../apps/warroom/) | SOC dashboard: topología viva, lanzador ataques, DROPs, telemetría | Standalone (corre en switch-borde o laptop) |
| **UI / Legacy** | [`apps/panel/`](../../apps/panel/), [`apps/portal_cautivo/`](../../apps/portal_cautivo/), [`apps/agente_802_1x/`](../../apps/agente_802_1x/), [`apps/tablero/`](../../apps/tablero/) | Panel admin, portal cautivo, agente 802.1X, tablero alertas R5 | Despliegue ad-hoc / referencias |
| **Política R1** | [`overlays/r1-ldap/ldif/`](../01-arquitectura/) | Estructura LDAP: usuarios, grupos, certificados | `infra/ctrl/ldap` (bootstrap) |
| **Política R2** | [`overlays/r2-policy/`](../01-arquitectura/) | `policy.yaml`, `policy_tables.py`, `portal_auth.py`, `vigilante.py`, `excepciones.py`, `roles_propios.py`, `generar_config_*.py` | `infra/ctrl/policy_mapper` (`/r2_policy:ro`, `PYTHONPATH=/app:/r2_policy`) |
| **Política R5** | [`overlays/r5-ids/local.rules`](../01-arquitectura/) | Reglas Suricata (ET Open + locales) | `infra/ids/suricata` |
| **Prioridades OF** | [`overlays/prioridades.yaml`](../01-arquitectura/) | Mapa único R1/R2/R5 | Verificado por [`tests/test_prioridades.py`](../../tests/test_prioridades.py) |

### Mapa de prioridades OpenFlow (mayor = se evalúa primero)

Este es el **contrato** entre R1, R2 y R5. Si dos reglas chocan, gana la de mayor número. Lo verifica [`test_prioridades.py`](../../tests/test_prioridades.py) contra el código real.

| Banda | Prioridad | Regla | Origen |
|-------|-----------|-------|--------|
| **R1** | 50000 | EAPOL puerto con sesión → controlador | `policy_mapper` |
| | 45000 | Lista negra suplantación (drop temporal) | `policy_mapper` |
| | 40000 | LLDP, BDDP, ARP, DHCP estándar ONOS | ONOS apps |
| **R5** | **42000** | **DROP por IP origen (integrador M09)** | `integrador` |
| | 41000 | Espejo SPAN a IDS (core) | `espejo.py` |
| **R2** | 40001 | Sesión (`in_port+eth_src` → `push_vlan+goto`) | `policy_tables` |
| | 40001 | Confianza (servidores, troncales → `NORMAL`) | `policy_tables` |
| | 40002 | Portal ARP / retorno | `portal_auth` |
| | 40003 | Reenvío ARP proactivo (tabla 60) | `vigilante` |
| | 40060 | **Prueba aislada capa 3** — **NO producción** | `vigilante` |
| | 40100 | Descubrimiento LLDP/BDDP | `vigilante` |
| | 40500 | DHCP cliente (UDP 68→67) | `policy_tables` |
| | 40600 | DHCP externo drop (puerto borde) | `policy_tables` |
| | 40510 | Meter DHCP/puerto (`campus-meters`) | `campus-meters` |
| | 50010 | Meter EAPOL/puerto (`campus-meters`) | `campus-meters` |
| | 40004 | MAB ARP acceso (fallback) | `vnrt_ops` |
| | 30000–30500 | Tablas de rol / excepciones | `policy_tables` / `excepciones` |
| | 1000 / 99 | Cuarentena (sin sesión) | `policy.yaml` |

> **Por qué importa:** R5 bloquea a 42000, **por encima** de la sesión R2 (40001) y del espejo (41000). Un DROP de perímetro siempre gana. El DHCP externo (40600) protege el borde del cliente del atacante. Los meters (`campus-meters`) viven en 40510/50010, justo sobre sus reglas base.

---

## 4. Despliegue real en VNRT: `deploy/vnrt/`

Orquesta Ansible desde `switch-borde` (único nodo con visibilidad a gestión + atacante). Inventario: [`deploy/vnrt/inventario.ini`](../../deploy/vnrt/inventario.ini) — **solo ctrl-2 activo**, sin cluster por ahora.

```bash
cd deploy/vnrt && ./lanzar.sh
```

**Secuencia de playbooks (en orden):**

| Playbook | Tag | Qué hace |
|----------|-----|----------|
| `00_comprobar.yml` | `comprobar` | Conectividad, claves, prerrequisitos |
| `02_disco.yml` | `disco` | Descubrimiento de switches/hosts |
| `05_recursos.yml` | `recursos` | Reservas, limpieza |
| `10_docker.yml` | `docker` | Instala Docker, configura daemon |
| `110_superadmin_equipo.yml` | — | Equipo superadmin (cert, LDAP, IP fija) |
| `20_controller.yml` | `controller` | Despliega `infra/ctrl` en ctrl-2 |
| `30_switches.yml` | `switches` | Conecta 5 switches a ONOS (OVS, OpenFlow) |
| `60_proactivo.yml` | — | Flujos proactivos (LLDP, ARP, tabla 60) |
| `65_vigilante.yml` | — | Vigilante: reenvío proactivo + watchdog caída |
| `68_vigilante_capa3_servicio.yml` | — | Capa 3: gateways, routing entre subredes |
| `70_fase_e.yml` | — | Fase E: integración completa |
| `71_consulta_hosts.yml` | — | Consulta estado hosts |
| `72_suplicante.yml` | — | Instala agente 802.1X en hosts |
| `74_token_agente.yml` | — | Configura tokens agente/portal |
| `75_server_ip_persistente.yml` | — | IP fija server |
| `76_gateway_arp.yml` | — | Gateway ARP (app `campus-gateway-arp`) |
| `80_caida_cable.yml` | — | Prueba resiliencia caída enlace |
| `82_dhcp_app.yml` | — | App DHCP ONOS (`campus-dhcp`) |
| `90_estado.yml` | `estado` | Verificación final: apps, switches, flujos, LDAP |
| `90_meters_app.yml` | — | App meters (`campus-meters`) |
| `95_diagnostico_lazos.yml` | — | Diagnóstico bucles |
| `97_viabilidad_capa3.yml` | — | Test viabilidad capa 3 |
| `99_freno_emergencia.yml` | — | Limpieza emergencia |

> **Estado actual (dic-2026):** ctrl-2 desplegado, 5 switches conectados. **R5 (sensores) no desplegado aún en VNRT** — ver [`03-estado/estado-vnrt-arch-v2-l3-2026-12-07.md`](../03-estado/estado-vnrt-arch-v2-l3-2026-12-07.md). Las apps `campus-dhcp`, `campus-meters`, `gateway-arp` existen en [`apps/onos/`](../../apps/onos/) pero **requieren generadores de configuración** pendientes de portar desde `topologia14-deploy`.

---

## 5. Navegación rápida al resto de `docs/`

### `01-arquitectura/` — Especificaciones técnicas (el "qué" y "por qué")

| Archivo | Define |
|---------|--------|
| [`capa3.md`](../01-arquitectura/capa3.md) | Routing, VIPs, gateways, subredes `10.0.0.0/16` |
| [`dhcp-por-subred.md`](../01-arquitectura/dhcp-por-subred.md) | `campus-dhcp`: rangos, opciones, lease |
| [`excepciones-por-sesion.md`](../01-arquitectura/excepciones-por-sesion.md) | API `/excepciones`, persistencia, panel |
| [`fase-e.md`](../01-arquitectura/fase-e.md) | Integración proactivo + vigilante + portal |
| [`flujos-proactivos.md`](../01-arquitectura/flujos-proactivos.md) | Tabla 60: difusión ARP/LLDP por árbol |
| [`meters-por-puerto.md`](../01-arquitectura/meters-por-puerto.md) | `campus-meters`: DHCP/EAPOL por puerto (pps/burst) |
| [`panel-admin.md`](../01-arquitectura/panel-admin.md) | UI: roles, permisos, cuentas, excepciones |
| [`vigilante.md`](../01-arquitectura/vigilante.md) | Reenvío proactivo + watchdog caída enlace |
| [`certificados-escalabilidad.md`](../01-arquitectura/certificados-escalabilidad.md) | PKI EAP-TLS, CA, renovación, límites |
| [`Escalabilidad_R2_calculo_reglas.docx`](../01-arquitectura/Escalabilidad_R2_calculo_reglas.docx) | R2: cálculo de reglas y escalado por nodos, recursos críticos, sesiones activas y nuevas (análisis teórico, tope 8000 por switch) |

### `02-despliegue/` — Guías operativas (el "cómo")

| Archivo | Propósito |
|---------|-----------|
| [`despliegue-ubuntu.md`](../02-despliegue/despliegue-ubuntu.md) | Guía maestra: VMs, Ansible, Docker, VNRT |
| [`procedimiento-vnrt-ctrl2.md`](../02-despliegue/procedimiento-vnrt-ctrl2.md) | Paso a paso slice single-controller |
| [`r5-despliegue.md`](../02-despliegue/r5-despliegue.md) | Sensores IDS + integrador + exporter |
| [`r5-flujos.md`](../02-despliegue/r5-flujos.md) | Flujos R5: espejo, DROP, reconciliación |
| [`validar-h1.md`](../02-despliegue/validar-h1.md) / [`validar-portal-dhcp.md`](../02-despliegue/validar-portal-dhcp.md) | Checklists de validación |

### `03-estado/` — Bitácoras y evidencias (el "qué pasó" y "qué falta")

| Archivo | Fecha / Foco |
|---------|--------------|
| [`estado-vnrt-arch-v2-l3-2026-12-07.md`](../03-estado/estado-vnrt-arch-v2-l3-2026-12-07.md) | Estado real slice L3 (7-dic) |
| [`avance-vigilante-2026-12-06.md`](../03-estado/avance-vigilante-2026-12-06.md) | Avance vigilante (6-dic) |
| [`pendientes-portal-superadmin-2026-12-06.md`](../03-estado/pendientes-portal-superadmin-2026-12-06.md) | Deuda portal/superadmin |
| [`rubrica-r1-r2-evidencias.md`](../03-estado/rubrica-r1-r2-evidencias.md) | Evidencias vs rúbrica del curso |
| [`plan-avance-r5.md`](../03-estado/plan-avance-r5.md) / [`pendientes-entrega-1.md`](../03-estado/pendientes-entrega-1.md) | Planificación histórica |

### `04-referencia/` — Estáticos (lo que no cambia)

| Archivo | Contenido |
|---------|-----------|
| [`tabla-ip-puertos.pdf`](tabla-ip-puertos.pdf) | Matriz completa 14 VMs (IP, MAC, puerto SSH, interfaz) |
| [`topologia.drawio`](topologia.drawio) / [`topology.jpeg`](topology.jpeg) | Topología editable + imagen |
| [`comandos-presentacion.md`](comandos-presentacion.md) | Comandos para demo/examen |
| [`comandos-presentacion-final.md`](comandos-presentacion-final.md) | Guion de la presentación final (R1 y R2): interfaces, panel, portal, validaciones del mapper y sondeo de servicios |
| [`panel-roles-permisos.md`](panel-roles-permisos.md) | Especificación roles (docente/alumno/soporte/invitado/superadmin) |
| [`consideraciones-vm-vnrt.pptx`](consideraciones-vm-vnrt.pptx) | Recursos VM, límites VNRT |

### `05-entregables/` — Académicos (inmutables)

| Archivo | Contenido |
|---------|-----------|
| [`avance-01-roles.md`](../05-entregables/avance-01-roles.md) | Roles del equipo (Avance 1) |
| [`entrega-1/`](../05-entregables/entrega-1/) | Enunciado + presentación parcial 1 |
| [`prompt-copilot-repos-ataques.md`](../05-entregables/prompt-copilot-repos-ataques.md) | Prompt generación ataques R5 |

---

## 6. Comandos de diagnóstico rápido (tenlos a mano)

```bash
# En cualquier VM
ip -br addr; ip -br link; ip route
ping -c 4 192.168.201.254   # gateway gestión

# En switch OVS
sudo ovs-vsctl show

# Policy Mapper (desde ctrl-2)
curl -H "Authorization: Bearer $PORTAL_TOKEN" http://192.168.201.2:5000/sesiones
curl http://192.168.201.2:5000/roles

# R5 Integrador (desde sensor)
r5ctl.py estado
r5ctl.py bloqueos
r5ctl.py alertas -n 20

# War Room (MOCK para probar UI sin tocar VMs)
MOCK_MODE=1 python3 apps/warroom/server.py  # http://localhost:8800
```

---

## 7. Cinco decisiones que no son triviales (y que te ahorrarán dolores de cabeza)

1. **`campus-dhcp` reemplaza al DHCP estándar de ONOS** — no lo actives sin desactivar antes `org.onosproject.dhcp`; los dos sirviendo el mismo rango es caos. Requiere acuerdo explícito del equipo, no un commit solitario.

2. **Cluster ONOS 3 nodos = compose idéntico** — la diferencia (IP propia, peers Raft, `RAFT_NODE_ID`) sale de `.env`. `node-ctrl-1` es el maestro indicado, pero el cluster decide.

3. **LDAP es multi-master de verdad** — réplica simétrica en los 3 ctrl. No hay "primario/secundario" en el compose; la replicación la resuelve OpenLDAP.

4. **Sesiones Policy Mapper persisten en disco + etcd** — `/var/lib/sdn-policy-mapper/sessions.json` (volumen host) sobrevive a reinicios; etcd da HA entre nodos. El logout del agente avisa al mapper vía `/sessions/logout` porque ONOS AAA no manda accounting a RADIUS.

5. **Espejo SPAN es cruzado e idempotente** — cada core espeja al sensor **opuesto** + el borde espeja a **ambos**. `espejo.py` lo instala una vez; volver a correrlo no rompe nada. Dos sensores = cobertura aunque uno caiga.

6. **War Room corre en `switch-borde`** — es el único nodo que ve tanto la red de gestión (`192.168.201.0/24`) como la del atacante (`10.20.11.x`). `MOCK_MODE=1` te deja desarrollar la UI en tu laptop sin VMs.

---

**Fuentes primarias:** [`topologia.drawio`](topologia.drawio), [`tabla-ip-puertos.pdf`](tabla-ip-puertos.pdf), [`infra/*/compose.yml`](../../infra/), [`overlays/prioridades.yaml`](prioridades.yaml). Este índice se actualiza cuando cambia la arquitectura; el detalle vivo está en [`01-arquitectura/`](../01-arquitectura/) y [`02-despliegue/`](../02-despliegue/).