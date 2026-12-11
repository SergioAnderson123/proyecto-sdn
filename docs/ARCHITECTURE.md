# Arquitectura Técnica Detallada — SDN Campus Grupo 4

> **Alcance:** este documento entra en el "cómo" y "por qué" de la topología física y el modelo de despliegue. Es la especificación que guía la implementación en `infra/`, `apps/`, `overlays/` y `deploy/vnrt/`. Para la vista general y navegación, ver [`DOCS.md`](DOCS.md).

---

## 1. Topología física — 14 VMs en VNRT (anatomía completa)

### 1.1 Diseño de planos de red: separación estricta

La arquitectura impone **dos planos lógicos aislados** que nunca comparten interfaz ni tabla de rutas:

| Plano | Subred | Gateway | Propósito | Tráfico típico |
|-------|--------|---------|-----------|----------------|
| **Gestión (rojo)** | `192.168.201.0/24` | `192.168.201.254` (sw-edge) | Administración, SSH, Ansible, Docker, APIs ONOS/RADIUS/LDAP, telemetría Prometheus | SSH, HTTPS (ONOS 8181, Policy Mapper 5000, RADIUS 1812/1813, LDAP 389, Prometheus 9108, Grafana 3000) |
| **Datos** | `10.0.0.0/16` (múltiples /24) | Distribuido (gateways por subred) | Tráfico de usuarios, servicios campus, ataques R5, flujos OpenFlow | DHCP, HTTP/HTTPS portal, MQTT, servicios campus, tráfico de ataque, SPAN/ERSPAN |

**Regla inviolable:** ningún DROP de R5 (prioridad 42000) puede cortar el plano de gestión. Por eso `192.168.201.0/24` está en `lista_blanca` de `topologia.yaml` y los medidores/meters nunca se aplican a `ens3`.

### 1.2 Asignación de interfaces por VM — mapa canónico

Cada VM tiene interfaces `ens3`–`ens9` con roles fijos. **Los nombres `ensX` son locales a cada VM**; `ens5` en sw-edge no es el mismo cable que `ens5` en sw-core-1.

#### Switch de borde — `switch-borde` (`sw-edge` / `host-jhon` en VNRT)
| Interfaz | Conecta a | Plano | Detalle |
|----------|-----------|-------|---------|
| `ens3` | Internet (WAN) | Externo | IP pública `10.20.11.14` (DHCP del proveedor VNRT) |
| `ens4` | `vm-atacante` (`host-jhon`) | Datos | Puerto de acceso del atacante; aislado por DHCP externo drop (pri 40600) |
| `ens5` | Red gestión | Gestión | `192.168.201.254/24` — **gateway de todo el plano rojo** |
| `ens6` | `sw-core-1` (`ens9`) | Datos | Uplink core-1 |
| `ens7` | `sw-core-2` (`ens9`) | Datos | Uplink core-2 |
| `ens8` | `node-sec-1` (`ens5`) | Datos | SPAN desde borde → sensor 1 |
| `ens9` | `node-sec-2` (`ens5`) | Datos | SPAN desde borde → sensor 2 |

**Función crítica:** DNAT de puertos SSH externos (5801–5832) → IPs gestión internas. `iptables` en `sw-edge` es el único punto de entrada desde Internet al plano de gestión.

#### Switches core — `sw-core-1` y `sw-core-2`
| Interfaz | Conecta a | Nota |
|----------|-----------|------|
| `ens3` | Red gestión | `192.168.201.13` / `.14` |
| `ens4` | Sensor correspondiente | SPAN: core-1 → sec-1 (`ens4`), core-2 → sec-2 (`ens4`) |
| `ens5` / `ens6` | `sw-acc-1` y `sw-acc-2` | Uplinks de acceso (en cruz para redundancia) |
| `ens7` | LAG al otro core | LACP 2 enlaces; **no se espeja** (tráfico interno core-core) |
| `ens8` | `server` (`ens4`/`ens5`) | Dual-homed: server conecta a ambos cores |
| `ens9` | `sw-edge` (`ens6`/`ens7`) | Downlink al borde |

**Espejo SPAN (clave R5):**
- core-1 espeja **entradas** `ens5`, `ens6`, `ens8` (accesos + server) → `node-sec-1` por `ens4` (MAC `fa:16:3e:fc:4b:dd`)
- core-2 espeja **entradas** `ens5`, `ens6`, `ens8` → `node-sec-2` por `ens4` (MAC `fa:16:3e:17:bd:b7`)
- **No se espeja** `ens7` (LAG core-core) ni `ens9` (borde) para evitar duplicados y bucles
- El borde espeja **todo** a ambos sensores (`ens8`→sec-1, `ens9`→sec-2) para visibilidad Norte-Sur

#### Switches de acceso — `sw-acc-1` y `sw-acc-2`
| Interfaz | Conecta a | Nota |
|----------|-----------|------|
| `ens3` | Red gestión | `.12` / `.11` |
| `ens4` | Host final | `h1-profesor` (acc-1) / `h2-alumno` (acc-2) |
| `ens5` / `ens6` | `sw-core-1` / `sw-core-2` | Uplinks duales; ECMP via grupos select ONOS |

#### Nodos de seguridad — `node-sec-1` y `node-sec-2`
| Interfaz | Conecta a | Modo |
|----------|-----------|------|
| `ens3` | Red gestión | `.31` / `.32` — API integrador, exporter 9108, SSH |
| `ens4` | SPAN desde core correspondiente | **Promiscuo** — captura todo tráfico espejado |
| `ens5` | `sw-edge` (`ens8`/`ens9`) | Datos — camino de retorno para bloqueos ONOS REST |

> **Por qué dos sensores:** cada core espeja al sensor **opuesto** (cruzado). Si core-1 cae, sec-2 sigue viendo tráfico de core-2 + borde. Cobertura 100% con un solo sensor vivo.

#### Controladores — `node-ctrl-1/2/3`
| Interfaz | Uso |
|----------|-----|
| `ens3` | **Única interfaz** — gestión + OpenFlow (6653) + REST (8181) + clustering (9876/9877) + Policy Mapper (5000) + RADIUS (1812/1813) + LDAP (389) |

**Diseño intencional:** los controladores **no tienen interfaces de datos**. Todo el tráfico de datos pasa por switches OVS; el controlador solo ve OpenFlow/REST. Esto simplifica seguridad y evita que un DROP de R5 aísle el controlador.

#### Servidor y hosts finales
| VM | Interfaz | Conecta a | IP datos (DHCP) |
|----|----------|-----------|-----------------|
| `server` | `ens3` | Gestión | `.23` |
| | `ens4` | `sw-core-1` (`ens8`) | `10.0.0.40` (biblioteca/portal) / `10.0.0.50` (DVWA/notas/MQTT) |
| | `ens5` | `sw-core-2` (`ens8`) | Dual-homed para HA |
| `h1-profesor` | `ens3` | Gestión | `.21` |
| | `ens4` | `sw-acc-1` (`ens4`) | `10.0.0.201` (alumno01) |
| `h2-alumno` | `ens3` | Gestión | `.22` |
| | `ens4` | `sw-acc-2` (`ens4`) | `10.0.0.202` (alumno02) |
| `vm-atacante` | `ens3` | Internet (DHCP pública) | — |
| | `ens4` | `sw-edge` (`ens4`) | `10.0.0.x` (red datos del atacante) |

### 1.3 Puertos SSH — matriz DNAT en `sw-edge`

| Puerto externo | Destino interno | VM |
|----------------|-----------------|-----|
| 22 | `192.168.201.254:22` | `sw-edge` |
| 5801–5803 | `.1/.2/.3:22` | `node-ctrl-1/2/3` |
| 5811–5814 | `.11/.12/.13/.14:22` | `sw-acc-1/2`, `sw-core-1/2` |
| 5821–5823 | `.21/.22/.23:22` | `h1-profesor`, `h2-alumno`, `server` |
| 5831–5832 | `.31/.32:22` | `node-sec-1/2` |
| 5824 | (pendiente) | `vm-atacante` |

**Comando canónico:** `ssh -p <puerto> ubuntu@10.20.11.14` desde cualquier equipo con Internet.

### 1.4 Identidad dual: nombres VNRT vs hostnames reales

| Nombre en VNRT / Diagrama | Hostname real (inventario Ansible) | Uso |
|---------------------------|-----------------------------------|-----|
| `host-bob` | `h1-profesor` | Profesor / alumno01 |
| `host-alice` | `h2-alumno` | Alumno / alumno02 |
| `host-jhon` | `vm-atacante` | Atacante R5 |
| `sw-edge` | `switch-borde` | Borde / gateway |
| `node-ctrl-1/2/3` | `node-ctrl-1/2/3` | Controladores |
| `sw-core-1/2` | `sw-core-1/2` | Core |
| `sw-acc-1/2` | `sw-acc-1/2` | Acceso |
| `node-sec-1/2` | `node-sec-1/2` | Sensores |
| `server` | `server` | Servicios |

**Nunca mezcles**: los playbooks Ansible usan hostnames reales; los diagramas y VNRT usan nombres VNRT.

---

## 2. Modelo de despliegue — `infra/`: un compose por rol

### 2.1 Principio rector: "Infraestructura inmutable, configuración inyectada"

Cada directorio bajo `infra/` es **un único `docker-compose.yml`** que define **todos los contenedores que corren en una VM de ese rol**. No hay composes por "fase" ni por "requerimiento". La identidad de la instancia (qué IP tiene, a qué peers se conecta, qué tokens usa) se inyecta **exclusivamente** vía:

1. **Archivo `.env`** — variables de entorno por VM (IP propia, IPs peers, tokens, flags)
2. **`topologia.yaml`** (solo `infra/ids/`) — descripción declarativa de la topología física para el integrador/espejo

> **Consecuencia:** para añadir un cuarto controlador, copias el `.env` de ctrl-3, cambias IP/RAFT_ID, y corres `./up.sh`. El compose no se toca.

### 2.2 `infra/ctrl/` — Nodo de control (ONOS + LDAP + Policy Mapper + RADIUS)

**Archivo:** [`infra/ctrl/compose.yml`](../../infra/ctrl/compose.yml)
**Servicios:** `onos`, `ldap`, `policy_mapper`, `radius`
**Red:** bridge `sdn` (`10.50.0.0/24` — red interna de contenedores, **no** es la red de gestión VNRT)

#### 2.2.1 ONOS (`onosproject/onos:2.7-latest`)
```yaml
environment:
  - ONOS_APPS=drivers,openflow,flowanalyzer,dhcp,acl,vpls
ports:
  - "6653:6653"   # OpenFlow
  - "8181:8181"   # REST
  - "8101:8101"   # Karaf/CLI
volumes:
  - ./onos-shared:/root/shared-host
```
- **Apps activadas por defecto:** `dhcp` es la app estándar de ONOS (org.onosproject.dhcp). **No** se activa `campus-dhcp` aquí (ver §2.2.4).
- **Clustering:** Atomix/Raft. Los 3 nodos comparten el mismo compose; `.env` define `ONOS_IP`, `ONOS_PEERS`, `RAFT_NODE_ID`. `node-ctrl-1` es líder inicial.
- **Persistencia:** `/root/onos/data` en contenedor; `onos-shared` en host para scripts/configs compartidos.

#### 2.2.2 OpenLDAP (`osixia/openldap:1.5.0`)
```yaml
environment:
  - LDAP_ORGANISATION=RedSDN
  - LDAP_DOMAIN=example.org
  - LDAP_ADMIN_PASSWORD=admin
volumes:
  - ../../overlays/r1-ldap/ldif/custom:/container/service/slapd/assets/config/bootstrap/ldif/custom:ro
  - ./ldap-conf:/etc/openldap/slapd.d
  - ./ldap-data:/var/lib/openldap/openldap-data
  - ./ldap-backups:/var/lib/openldap/openldap-backups
ports:
  - "1389:389"   # LDAP plano (389 en contenedor → 1389 en host)
```
- **Multi-master real:** los 3 nodos LDAP son pares simétricos. No hay "primario/secundario" en el compose. La replicación la gestiona OpenLDAP (syncrepl) entre los 3 `node-ctrl-*`.
- **Bootstrap:** [`overlays/r1-ldap/ldif/`](../01-arquitectura/) define estructura: `ou=users`, `ou=groups`, `ou=devices`, certificados EAP-TLS en `userCertificate`.

#### 2.2.3 Policy Mapper (build local → FastAPI)
```yaml
build:
  context: ./policy_mapper          # Dockerfile + requirements.txt
container_name: policy_mapper
environment:
  - ONOS_HOST=onos
  - ONOS_PORT=8181
  - AAA_CACHE_TTL_S=${AAA_CACHE_TTL_S:-0.05}
  - AGENTE_TOKEN=${AGENTE_TOKEN:-}
  - PORTAL_TOKEN=${PORTAL_TOKEN:-}
  - PRESENCIA_TOKEN=${PRESENCIA_TOKEN:-}
  - SESSION_STATE_FILE=/var/lib/policy_mapper/sessions.json
  - EXCEPCIONES_PATH=/var/lib/policy_mapper/excepciones.yaml
  - ROLES_PATH=/var/lib/policy_mapper/roles.yaml
  - PYTHONPATH=/app:/r2_policy
ports:
  - "5000:5000"
volumes:
  - ../../apps/onos/policy_mapper:/app:ro
  - ../../overlays/r2-policy:/r2_policy:ro
  - /var/lib/sdn-policy-mapper:/var/lib/policy_mapper
depends_on:
  - onos
```
- **Código:** [`apps/onos/policy_mapper/`](../../apps/onos/policy_mapper/) (montado `/app:ro`) — sesiones, portal, ascenso, Session Manager, eventos.
- **Política R2:** [`overlays/r2-policy/`](../01-arquitectura/) (montado `/r2_policy:ro`) — `policy.yaml`, `policy_tables.py`, `portal_auth.py`, `vigilante.py`, `excepciones.py`, `roles_propios.py`, generadores de config.
- **Persistencia dual:**
  - **Disco:** `/var/lib/sdn-policy-mapper/` (volumen host) → `sessions.json`, `excepciones.yaml`, `roles.yaml` sobreviven a reinicio de contenedor.
  - **etcd:** clúster etcd (externo o embebido) para HA entre los 3 policy_mapper. El logout del agente 802.1X escribe en etcd para que todos los nodos invaliden la sesión inmediatamente (ONOS AAA no manda accounting a RADIUS).
- **Tokens (inyectados por `.env`):**
  - `AGENTE_TOKEN` — agente 802.1X en hosts (POST `/sessions/logout`)
  - `PORTAL_TOKEN` — portal cautivo (POST `/sesiones`, `/excepciones`)
  - `PRESENCIA_TOKEN` — app `campus-dhcp` (aviso `/sessions/ausente`); si vacío, endpoint desactivado

#### 2.2.4 FreeRADIUS (build local → copia raddb en imagen)
```yaml
build:
  context: ../../apps/radius
  dockerfile: ../../infra/ctrl/radius/Dockerfile
ports:
  - "1812:1812/udp"
  - "1813:1813/udp"
depends_on:
  - ldap
  - policy_mapper
```
- **Certificados EAP-TLS:** [`apps/radius/raddb/certs/`](../../apps/radius/raddb/certs/) — CA, server, client, usuarios (alumno01–03, profesor01–02, support01). Se copian en la imagen en build (symlinks en `raddb/certs/` requieren build).
- **Autenticación:** LDAP backend (`mods-available/ldap`) + EAP-TLS. Policy Mapper consulta vía REST para autorización post-autenticación (VLAN, rol, excepciones).
- **Accounting:** ONOS AAA 2.7 **no envía accounting a RADIUS** tras EAPOL-Logoff. Por eso el agente 802.1X avisa al Policy Mapper directamente (`POST /sessions/logout` con `AGENTE_TOKEN`).

#### 2.2.5 `infra/ctrl/up.sh` — orquestación del nodo
```bash
#!/bin/bash
# 1. Carga .env (exporta ONOS_IP, ONOS_PEERS, RAFT_NODE_ID, AGENTE_TOKEN, etc.)
# 2. docker compose up -d
# 3. Espera ONOS healthy (REST 8181)
# 4. Instala apps extra vía REST: SADIS, AAA (OpenCORD) — no vienen en la imagen
# 5. Configura clustering Raft si peers definidos
```
**Idempotente:** correrlo dos veces no rompe nada.

### 2.3 `infra/ids/` — Sensor IDS (Suricata + Integrador + Exporter + Espejo)

**Archivo:** [`infra/ids/compose.yml`](../../infra/ids/compose.yml)
**Perfiles Docker Compose:**
- `default`: `suricata`, `integrador`
- `monitoring`: `exporter` (puerto 9108)
- `setup`: `espejo` (instalación SPAN en cores)

#### 2.3.1 Variables de entorno compartidas (`x-r5-env` anchor)
```yaml
x-r5-env: &r5-env
  ONOS_USER: ${ONOS_USER:-onos}
  ONOS_PASS: ${ONOS_PASS:-rocks}
  APP_ID: org.campus.r5
  TOPOLOGIA: /opt/r5/topologia.yaml
  SENSOR: ${SENSOR:?falta SENSOR (nodo-sec-1 o nodo-sec-2)}
  EVE_PATH: /var/log/suricata/eve-alerts.json
  STATE_PATH: /var/lib/integrador/state.json
  P_R5: ${P_R5:-42000}
  MAX_SEVERITY: ${MAX_SEVERITY:-2}
  BLOCK_SEC: ${BLOCK_SEC:-300}
  R5_TOKEN: ${R5_TOKEN:-}     # Igual que R5_TOKEN en Policy Mapper .env
```

#### 2.3.2 Suricata (`jasonish/suricata:7.0.8`)
```yaml
network_mode: host
cap_add: [NET_ADMIN, NET_RAW, SYS_NICE]
environment:
  IDS_IFACES: ${IDS_IFACES:?falta IDS_IFACES}
  SURICATA_ET: ${SURICATA_ET:-0}
entrypoint: ["/bin/bash", "/opt/r5/entrypoint.sh"]
volumes:
  - suricata-log:/var/log/suricata
  - suricata-rules:/var/lib/suricata
  - ../../overlays/r5-ids/local.rules:/opt/r5/local.rules:ro
  - ../../apps/ids/suricata/entrypoint.sh:/opt/r5/entrypoint.sh:ro
  - ../../apps/ids/suricata/af_packet.py:/opt/r5/af_packet.py:ro
  - ../../apps/ids/integrador/topologia.py:/opt/r5/codigo/topologia.py:ro
  - ${TOPOLOGIA_ARCHIVO}:/opt/r5/topologia.yaml:ro
```
- **`network_mode: host`** — **crítico**. Suricata debe ver tráfico real en NICs físicas (`ens4`, `ens5`). No funciona en bridge.
- **`IDS_IFACES`** — inyectado por `up.sh` desde `topologia.yaml` (ej: `ens4,ens5`).
- **Reglas:** ET Open (auto-descargado si `SURICATA_ET=1`) + [`overlays/r5-ids/local.rules`](../01-arquitectura/) (firmas específicas del lab).

#### 2.3.3 Integrador M09 (`r5-integrador:local` — build local)
```yaml
build:
  context: .
image: r5-integrador:local
environment: *r5-env
volumes:
  - ../../apps/ids/integrador:/opt/r5/codigo:ro
  - suricata-log:/var/log/suricata:ro
  - integrador-state:/var/lib/integrador
  - ${TOPOLOGIA_ARCHIVO}:/opt/r5/topologia.yaml:ro
depends_on:
  - suricata
```
**Lógica (apps/ids/integrador/integrador.py):**
1. Lee `eve-alerts.json` (cola, `POLL_SEC=0.05s`)
2. Filtra: `severity <= MAX_SEVERITY`, IP no en `lista_blanca`, red en `home`
3. Para cada alerta: `POST /flows` a ONOS REST con `APP_ID=org.campus.r5`, prioridad `P_R5=42000`, `timeout=BLOCK_SEC=300s`
4. Persiste estado en `state.json` (IP bloqueada, switch, prioridad, timestamp, expiración)
5. **Reconciliación** cada `RECONCILE_SEC=10s`: re-lee flujos ONOS, limpia expirados, re-aplica si Suricata sigue alertando

**Failover ONOS:** `topologia.yaml` lista `onos.urls` (solo `ctrl-2` en VNRT actual). Si el primero no responde, prueba el siguiente. **Los DROP deben ir al ONOS que tiene los switches** (ctrl-2 en VNRT).

#### 2.3.4 Exporter Prometheus (profile `monitoring`)
```yaml
profiles: ["monitoring"]
command: ["python3", "-u", "/opt/r5/codigo/exporter.py"]
ports:
  - "9108:9108"
```
**Métricas expuestas (`:9108/metrics`):**
- `r5_alerts_per_minute` — tasa de alertas Suricata
- `r5_blocks_active` — DROPs vigentes
- `r5_block_duration_seconds` — histograma de tiempo de bloqueo
- `r5_packets_captured` — contadores Suricata
- `r5_onos_reachable` — 1/0 salud ONOS REST

#### 2.3.5 Espejo SPAN (profile `setup`)
```yaml
profiles: ["setup"]
command: ["python3", "/opt/r5/codigo/espejo.py"]
```
**Ejecución manual:** `docker compose run --rm espejo` o `docker compose run --rm espejo python3 /opt/r5/codigo/espejo.py --descubrir`

**Lógica (`apps/ids/integrador/espejo.py`):**
1. Descubre switches en ONOS (`/devices`)
2. Para cada core en `topologia.yaml.cores`:
   - Crea `MirroringConfig` en ONOS: `src-ports` = `entradas` (accesos + server), `dst-port` = puerto `espejo` del sensor correspondiente
   - Usa `deviceId` y `puerto` (MAC) de `topologia.yaml`
3. Para `switch-borde`: espeja `entradas` a **ambos** sensores
4. **Idempotente:** volver a correrlo no duplica espejos (ONOS rechaza duplicados)

#### 2.3.6 `infra/ids/up.sh` — orquestación del sensor
```bash
# 1. Carga .env (SENSOR=nodo-sec-1, IDS_IFACES=ens4,ens5, R5_TOKEN=..., etc.)
# 2. Genera TOPOLOGIA_ARCHIVO temporal con topologia.yaml resuelto
# 3. Configura NICs en host: ip link set ens4 promisc on; ip link set ens5 promisc on
# 4. docker compose up -d
# 5. docker compose --profile setup run --rm espejo   # instala SPAN en cores
```
**Un compose por sensor:** `SENSOR` y `IDS_IFACES` cambian; el compose es idéntico.

#### 2.3.7 `infra/ids/topologia.yaml` — fuente de verdad para R5
```yaml
onos:
  urls: [http://192.168.201.2:8181/onos/v1]
policy_mapper:
  urls: [http://192.168.201.2:5000]
redes:
  home: [10.0.0.0/16]
  externa: [203.0.113.0/24]
  control: [192.168.201.0/24]
  lista_blanca: [10.0.0.10/32, 10.0.0.40/32, 10.0.0.50/32, 10.0.0.60/32, 10.0.0.250/32]
sensores: [node-sec-1, node-sec-2]
cores:
  - nombre: switch-borde
    device: of:000052ca28945241
    entradas: [ens4, ens6, ens7]
    espejo:
      node-sec-1: {puerto: ens8, mac: "fa:16:3e:91:45:c0"}
      node-sec-2: {puerto: ens9, mac: "fa:16:3e:00:5d:c2"}
  - nombre: sw-core-1
    device: of:00007e3401ecd842
    entradas: [ens5, ens6, ens8]
    espejo:
      node-sec-1: {puerto: ens4, mac: "fa:16:3e:fc:4b:dd"}
  - nombre: sw-core-2
    device: of:000076f83813d34e
    entradas: [ens5, ens6, ens8]
    espejo:
      node-sec-2: {puerto: ens4, mac: "fa:16:3e:17:bd:b7"}
accesos:
  - {nombre: sw-acc-1, device: "of:0000e6925d87354b"}
  - {nombre: sw-acc-2, device: "of:0000766a0c84c741"}
```
- **Se versiona** (a diferencia de `topologia.example.yaml`): es la topología oficial del grupo.
- `device` (OpenFlow deviceId) y `mac` (puerto espejo) **cambian si el slice se recrea**. Verificar con `espejo.py --descubrir` e `infra/ids/macs.sh`.

### 2.4 `infra/monitoring/` — Prometheus + Grafana centralizado

**Archivo:** [`infra/monitoring/compose.yml`](../../infra/monitoring/compose.yml)
```yaml
services:
  prometheus:
    image: prom/prometheus:v2.47.0
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml:ro
    ports: ["9090:9090"]
  grafana:
    image: grafana/grafana:10.1.0
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning:ro
    ports: ["3000:3000"]
```
**`prometheus.yml`** scraptea `exporter:9108` de **cada sensor** (IPs definidas en `topologia.yaml` de cada sensor). Dashboards en `grafana/provisioning/dashboards/`.

**Fuera de los sensores** — no consume recursos de `node-sec-*`.

### 2.5 `infra/core/` — OVS en contenedor (laboratorio)

**Archivo:** [`infra/core/compose.yml`](../../infra/core/compose.yml)
```yaml
services:
  ovs:
    image: custom/ovs:2.17
    privileged: true
    network_mode: host
    cap_add: [NET_ADMIN, SYS_MODULE]
    volumes:
      - /lib/modules:/lib/modules:ro
```
**Propósito:** réplica de laboratorio de `sw-core-*` para pruebas locales sin VNRT. No se usa en producción VNRT.

### 2.6 `infra/server/` — Servicios campus (estáticos)

**Archivo:** [`infra/server/docker-compose.yml`](../../infra/server/docker-compose.yml)
```yaml
services:
  virtual_library:
    image: httpd:2.4
    ports: ["8001:80"]
    volumes: [./virtual_library:/usr/local/apache2/htdocs:ro]
  # ... 7 servicios más (learning_platform, university_portal, student_records, research_database, print_server, network_management, grade_system)
```
8 contenedores `httpd` sirviendo HTML estático. Puertos 8001–8003, 8101–8105. Ver [`services/README.md`](../services/README.md).

### 2.6.1 Catálogo de servicios campus (matriz de acceso)

La definición autorizada vive en [`overlays/r2-policy/policy.yaml`](../01-arquitectura/prioridades.yaml) → sección `services`. Cada servicio tiene IP fija en el plano de datos y puerto TCP; el Policy Mapper instala flujos OpenFlow según la **matriz de reglas** (`rules`) que cruza **rol** (origen) vs **servicio** (destino).

| Servicio | IP datos | Puerto TCP | Descripción | VLAN destino (según rol) | Quién accede (según `rules`) |
|----------|----------|------------|-------------|---------------------------|------------------------------|
| **virtual_library** | `10.0.0.40` | 8001 | Biblioteca virtual | 10 (docente), 20 (alumno) | `administrator` ✓, `professor` ✓, `student` ✓, `guest` ✗, `superadmin` ✓ |
| **learning_platform** | `10.0.0.40` | 8002 | Plataforma de aprendizaje | 10, 20 | `administrator` ✓, `professor` ✓, `student` ✓, `guest` ✗, `superadmin` ✓ |
| **university_portal** | `10.0.0.40` | 8003 | Portal universitario | 10, 20, 50 | `administrator` ✓, `professor` ✓, `student` ✓, `guest` ✓, `superadmin` ✓ |
| **grade_system** | `10.0.0.50` | 8101 | Sistema de notas | 10 | `administrator` ✓, `professor` ✓, `student` ✗, `guest` ✗, `superadmin` ✓ |
| **student_records** | `10.0.0.50` | 8102 | Registro de alumnos | 10 | `administrator` ✓, `professor` ✗, `student` ✗, `guest` ✗, `superadmin` ✓ |
| **research_database** | `10.0.0.50` | 8103 | Base de datos de investigación | 10, 20 | `administrator` ✓, `professor` ✓, `student` ✗, `guest` ✗, `superadmin` ✓ |
| **print_server** | `10.0.0.50` | 8104 | Servidor de impresión | 10 | `administrator` ✓, `professor` ✓, `student` ✗, `guest` ✗, `superadmin` ✓ |
| **network_management** | `10.0.0.50` | 8105 | Gestión de red | 10 | `administrator` ✓, `professor` ✗, `student` ✗, `guest` ✗, `superadmin` ✓ |
| **admin_panel** | `10.0.0.50` | 8480 | Panel admin de la red (/panel/*) | 45 (superadmin) | **Solo `superadmin` ✓** (ni `administrator`) |
| **internet** | `203.0.113.0/24` | — | Salida a Internet | 10, 20 | `administrator` ✓, `professor` ✓, `student` ✓, `guest` ✗, `superadmin` ✓ |

> **Notas clave:**
> - **Dos subredes de servicios**: `10.0.0.40` (biblioteca, portal, plataforma) y `10.0.0.50` (notas, investigación, impresión, red, panel).
> - **`admin_panel` (8480)** es **exclusivo de `superadmin`** (tabla 45). Ni siquiera `administrator` (soporte TI) accede.
> - **`internet`** no tiene host físico en VNRT; solo tiene reglas en `policy.yaml`. El tráfico externo sale por `sw-edge` (NAT).
> - **`guest` (invitado, tabla 50)** solo accede a `university_portal` e `internet`.
> - **`superadmin`** (tabla 45) tiene matriz **propia** (no hereda de `administrator`): cambios futuros a soporte no afectan a superadmin y viceversa.

### 2.6.2 Especificación completa de `overlays/r2-policy/policy.yaml`

Este archivo es el **contrato de control de acceso** de R2. Lo consume `policy_tables.py` y `policy_mapper` (montado en `/r2_policy:ro`). Define:

#### Roles → Matriz + Tabla OpenFlow (VLAN)
| Rol LDAP | Matriz `rules` | Tabla OF / VLAN | Notas |
|----------|----------------|-----------------|-------|
| `docente` | `professor` | 10 | Profesor con cert 802.1X |
| `alumno` | `student` | 20 | Alumno con cert 802.1X |
| `soporte` | `administrator` | 40 | Soporte TI (grupo LDAP `soporteTI`) |
| `invitado` | `guest` | 50 | Entra por portal cautivo (usuario/contraseña) |
| `superadmin` | `superadmin` | 45 | **Equipo dedicado**, 802.1X, **no usa portal**; panel admin exclusivo |
| — | (cuarentena) | 99 | Sin sesión: solo ARP + TCP al portal |

> **Tabla 30** reservada para IoT/MAB (no usada aún). **Tabla 99** = cuarentena.

#### Ascenso por portal cautivo
| Rol base | Puede ascender a | Condición |
|----------|------------------|-----------|
| `alumno` | `docente` | Usuario LDAP con rol `docente` hace login en portal **desde la misma MAC** que tiene sesión 802.1X activa en ONOS AAA (`/onos/aaa/app/users`). `ascenso_exigir_ubicacion: true` exige que ONOS AAA tenga la MAC autorizada.

> Al cerrar sesión en portal o vencer `portal.duracion_s`, el equipo vuelve al rol base. Si re-autentica por 802.1X o se desconecta, el ascenso se anula.

#### Cuarentena
| Parámetro | Valor |
|-----------|-------|
| Tabla | 99 |
| Comportamiento | Host SIN sesión (invitado pre-login, IoT pre-MAB, equipo sin autenticar) → VLAN 99. Tabla 99 solo permite ARP y TCP al portal (`portal.ip: 10.0.0.60`). DHCP pasa por tabla 0 (prio 40500) al controlador (app DHCP ONOS). Al iniciar sesión (802.1X, portal, MAB) el flujo de sesión (prio 40001) saca al host de cuarentena. |

#### Portal cautivo
| Parámetro | Valor |
|-----------|-------|
| IP / MAC / Puerto | `10.0.0.60` / `02:00:00:00:00:60` / 8080 |
| Switches de acceso (DPID reales) | `of:0000e6925d87354b` (sw-acc-1), `of:0000766a0c84c741` (sw-acc-2) |
| Desvíos HTTP | `10.0.0.40:8003` (university_portal) → portal puerto 8083 |
| Grupos LDAP → Rol | `profesor`→`docente` (solo ascenso), `invitado`→`invitado` |
| Login directo (sin sesión 802.1X) | Solo `invitado` (`profesor` solo vía ascenso) |
| `superadmin` | **No usa portal** (entra por 802.1X como equipo) |
| Duración sesión | `invitado`: 1800s (30 min), `default`: 28800s (8h) |
| Sesiones 802.1X | No vencen: terminan con `POST /sessions/logout` del agente |

#### Panel de administración (`/panel/login`)
| Grupo LDAP | Rol panel |
|------------|-----------|
| `superadmin` | `superadmin` |

> **Separado de `portal.grupos`**: el superadmin no está en `portal.grupos` (no usa portal cautivo), pero su grupo LDAP `superadmin` es el **único** que entra al panel.

#### Switches/puertos de confianza (`trusted`)
| DPID | Puertos |
|------|---------|
| `of:0000000000000001` | `[4]` (enlace a s2) |
| `of:0000000000000002` | `all` (todos los puertos) |

> Tráfico en puertos de confianza → acción `NORMAL` (prio 40001 `confianza`), **no pasa por tablas de rol**.

#### Matriz de reglas completa (`rules`)

La tabla abajo resume **todas** las reglas de `policy.yaml`. `src` = rol matriz, `dst` = servicio, `allow` = permiso.

| Servicio \ Rol | administrator | professor | student | guest | superadmin |
|-----------------|---------------|-----------|---------|-------|------------|
| **grade_system** | ✓ | ✓ | ✗ | ✗ | ✓ |
| **virtual_library** | ✓ | ✓ | ✓ | ✗ | ✓ |
| **learning_platform** | ✓ | ✓ | ✓ | ✗ | ✓ |
| **university_portal** | ✓ | ✓ | ✓ | ✓ | ✓ |
| **student_records** | ✓ | ✗ | ✗ | ✗ | ✓ |
| **research_database** | ✓ | ✓ | ✗ | ✗ | ✓ |
| **print_server** | ✓ | ✓ | ✗ | ✗ | ✓ |
| **network_management** | ✓ | ✗ | ✗ | ✗ | ✓ |
| **internet** | ✓ | ✓ | ✓ | ✗ | ✓ |
| **admin_panel** | ✗ | ✗ | ✗ | ✗ | **✓** |

> **Patrón:** `administrator` = soporte TI (acceso admin completo menos panel). `professor` = acceso académico + impresión + internet. `student` = solo biblioteca, plataforma, portal universitario, internet. `guest` = solo portal universitario + internet. `superadmin` = todo + panel exclusivo.

#### Excepciones por cuenta (`excepciones.py`)
| Qué son | Restricciones |
|---------|---------------|
| Abren **solo** a una cuenta LDAP puntual, **mientras tiene sesión**, servicios que su rol **no tiene** | Nunca quitan permisos que el rol ya da. Restringidas a cuentas de **PERSONA** (`roles: [docente]` por defecto), **nunca** a identidades de equipo (ej. `alumno01` es equipo de aula). Se guardan en `excepciones.yaml` (no versionado). El panel admin (`POST/DELETE /panel/excepciones/{usuario}`) las escribe. |

---

## 3. Archivos de entorno (`.env`) — la única diferencia entre instancias

### 3.1 `infra/ctrl/.env` (ejemplo para `node-ctrl-2`)
```bash
# Identidad del nodo
ONOS_IP=192.168.201.2
ONOS_PEERS=192.168.201.1,192.168.201.3
RAFT_NODE_ID=2

# Tokens compartidos (deben coincidir en los 3 ctrl y en sensores R5)
AGENTE_TOKEN=secreto_agente_8021x
PORTAL_TOKEN=secreto_portal_cautivo
PRESENCIA_TOKEN=secreto_campus_dhcp
R5_TOKEN=secreto_r5_integrador
AAA_CACHE_TTL_S=0.05
PORTAL_MAX_INTENTOS=5
PORTAL_MAX_INTENTOS_EQUIPO=15
```

### 3.2 `infra/ids/.env.node-sec-1`
```bash
SENSOR=node-sec-1
IDS_IFACES=ens4,ens5
R5_TOKEN=secreto_r5_integrador
ONOS_USER=onos
ONOS_PASS=rocks
P_R5=42000
MAX_SEVERITY=2
BLOCK_SEC=300
```

### 3.3 `infra/ids/.env.node-sec-2`
```bash
SENSOR=node-sec-2
IDS_IFACES=ens4,ens5
# Resto idéntico a sec-1
```

> **Nunca comitees `.env` con secretos reales.** El repo trae `.env.example`. Los secretos se generan en despliegue (`deploy/vnrt/74_token_agente.yml`) y se inyectan en cada VM.

---

## 4. Flujo de datos end-to-end — cómo encajan las piezas

### 4.1 Autenticación 802.1X (R1)

```mermaid
sequenceDiagram
    autonumber
    actor Host as h1-profesor (alumno01)
    participant Switch as sw-acc-1
    participant Ctrl as node-ctrl-2 (Policy Mapper)
    participant RADIUS as FreeRADIUS
    participant LDAP as OpenLDAP

    Host->>Switch: EAPOL-Start
    Switch->>Ctrl: EAPOL (prio 50000)
    Ctrl->>Switch: EAP-Request/Identity
    Switch->>Host: EAP-Request/Identity
    Host->>Switch: EAP-Response (cert alumno01)
    Switch->>Ctrl: EAPOL (prio 50000)
    Ctrl->>RADIUS: RADIUS Access-Request (EAP-TLS)
    RADIUS->>LDAP: LDAP bind (verifica cert + grupo)
    LDAP-->>RADIUS: OK
    RADIUS-->>Ctrl: Access-Accept (VLAN=10, rol=alumno)
    Ctrl->>Switch: OpenFlow: Sesión (prio 40001)<br/>in_port=1, eth_src=MAC → push_vlan=10, goto_table=10
    Switch->>Host: EAP-Success

    Note right of Host: Logout: link down / botón<br/>POST /sessions/logout + AGENTE_TOKEN<br/>→ Policy Mapper borra sesión + flujos<br/>→ invalida en etcd (HA)
```

- **Policy Mapper** decide VLAN/rol consultando LDAP + `policy.yaml` + excepciones.
- **Prioridad 50000** (EAPOL con sesión) asegura que el logoff no se pierda aunque la sesión (40001) ya esté instalada.
- **Logout:** agente detecta `link down` o usuario pulsa "Desconectar" → `POST /sessions/logout` con `AGENTE_TOKEN` → Policy Mapper borra sesión + flujos + avisa a etcd.

### 4.2 Portal cautivo (R1 fallback + R2)

```mermaid
sequenceDiagram
    autonumber
    actor Host as h2-alumno (sin cert)
    participant Switch as sw-acc-2
    participant Ctrl as node-ctrl-2 (Policy Mapper)
    participant Portal as server:8443 (HTTPS)

    Host->>Switch: HTTP (cualquier destino)
    Switch->>Ctrl: Packet-in (prio 35000 portal)
    Ctrl->>Switch: OpenFlow: redirect to portal (prio 35000)
    Switch->>Host: HTTP 302 → https://portal:8443
    Host->>Portal: HTTPS (credenciales)
    Portal->>Ctrl: POST /sesiones (PORTAL_TOKEN)
    Ctrl->>Portal: 200 OK: VLAN=50 (invitado)
    Ctrl->>Switch: OpenFlow: Sesión (prio 40001)<br/>in_port=1, eth_src=MAC → push_vlan=50, goto_table=50

    Note right of Ctrl: MAB fallback: si no hay 802.1X,<br/>policy_mapper usa MAC + portal_auth.py<br/>para dar acceso invitado (VLAN 50)
```

- **Portal** corre en `server` (IP fija `10.0.0.60`), HTTPS con cert autofirmado generado por `slice.py`.
- **MAB fallback:** si host no habla 802.1X, `policy_mapper` usa MAC + `portal_auth.py` para dar acceso invitado (VLAN 50).

### 4.3 Detección y bloqueo R5 (perímetro)

```mermaid
sequenceDiagram
    autonumber
    actor Atacante as vm-atacante
    participant Core as sw-core-1
    participant Sensor as node-sec-1 (Suricata + Integrador)
    participant Ctrl as node-ctrl-2 (ONOS REST)

    Atacante->>Core: SYN flood / scan / exploit
    Core->>Sensor: SPAN (espejo entradas ens5,ens6,ens8 → ens4)
    Sensor->>Sensor: Suricata analiza (ens4 promiscuo)
    Sensor->>Sensor: eve-alerts.json (cola, POLL_SEC=0.05s)
    Sensor->>Sensor: Integrador filtra:<br/>severity ≤ MAX_SEVERITY<br/>IP ∉ lista_blanca<br/>IP ∈ home (10.0.0.0/16)
    Sensor->>Ctrl: POST /flows (APP_ID=org.campus.r5)<br/>prioridad=42000 (P_R5)<br/>timeout=300s (BLOCK_SEC)
    Ctrl->>Core: OpenFlow: DROP src=IP_atacante (prio 42000)
    
    Note right of Ctrl: prio 42000 > sesión (40001) > confianza (40001) > espejo (41000)<br/>Perímetro SIEMPRE gana
    Note right of Sensor: Reconciliación cada 10s (RECONCILE_SEC):<br/>re-lee flujos ONOS, limpia expirados,<br/>re-aplica si Suricata sigue alertando
```

- **Espejo cruzado:** core-1 → sec-1, core-2 → sec-2, borde → ambos.
- **DROP a 42000** gana a **todo** (sesión 40001, confianza 40001, espejo 41000). Perímetro es prioridad absoluta.
- **Reconciliación:** integrador re-aplica DROPs cada 10s; expira a 300s (`BLOCK_SEC`).

### 4.4 Reenvío proactivo y vigilante (R2 capa 3) + Meters

```mermaid
sequenceDiagram
    autonumber
    actor HostA as 10.0.1.x (h1-profesor)
    participant Acc as sw-acc-1
    participant Core as sw-core-1
    participant Ctrl as node-ctrl-2 (Vigilante)
    actor HostB as 10.0.2.x (h2-alumno)

    HostA->>Acc: ARP who-has 10.0.2.10
    Acc->>Core: Packet-in (prio 40003 ARP)
    Core->>Ctrl: Packet-in (prio 40003)
    Ctrl->>Core: Flow: goto_table=60 (árbol difusión)
    Core->>Acc: Flood ARP por tabla 60
    Acc->>HostB: ARP request
    HostB->>Acc: ARP reply
    Acc->>Core: ARP reply
    Core->>Acc: ARP reply
    Acc->>HostA: ARP reply

    HostA->>Acc: IPv4 to 10.0.2.10
    Acc->>Core: Packet-in (L3 lookup)
    Core->>Ctrl: Packet-in (tabla 62)
    Ctrl->>Core: Flow: IPv4 forward (tabla 62)
    Core->>Acc: Forward
    Acc->>HostB: IPv4

    Note right of Ctrl: Tabla 60: difusión ARP/LLDP/BDDP por árbol (sin bucles)<br/>Tabla 62: rutas IPv4 entre subredes 10.0.1/24 ↔ 10.0.2/24 ↔ 10.0.0/24<br/>Vigilante detecta caída enlace (LLDP/BDDP timeout) y re-calcula en < 2s

    %% Meters (separado visualmente)
    participant Meter as campus-meters
    HostA->>Acc: DHCP Discover (68→67)
    Acc->>Ctrl: Packet-in (prio 40510 meter DHCP/puerto)
    Ctrl->>Acc: Flow: allow + meter (10 pps, burst 10)
    
    HostA->>Acc: EAPOL (re-autenticación)
    Acc->>Ctrl: Packet-in (prio 50010 meter EAPOL/puerto)
    Ctrl->>Acc: Flow: allow + meter (20 pps, burst 20)

    Note right of Meter: DHCP meter (40510) > DHCP general (40500) > DROP DHCP externo (40600)<br/>EAPOL meter (50010) > EAPOL sesión (50000)<br/>Evita saturación plano de control
```

- **Tabla 60 (reenvío):** difusión controlada de ARP/LLDP/BDDP por árbol (sin bucles).
- **Tabla 62 (capa 3):** rutas IPv4 entre subredes (`10.0.1.0/24` ↔ `10.0.2.0/24` ↔ `10.0.0.0/24` servicios).
- **Vigilante** (`overlays/r2-policy/vigilante.py`): detecta caída de enlace (LLDP/BDDP timeout) y re-calcula árbol + flujos proactivos en < 2s.
- **DHCP meter (40510)** > DHCP general (40500) > DROP DHCP externo (40600).
- **EAPOL meter (50010)** > EAPOL sesión (50000).
- Evita saturación de plano de control por hosts maliciosos o bucles.

---

## 5. Puntos de fallo y decisiones de diseño

| Componente | Riesgo | Mitigación |
|------------|--------|------------|
| **Policy Mapper (3 nodos)** | Punto único de decisión de autorización | HA via etcd + persistencia disco; 3 réplicas idénticas |
| **ONOS cluster (3)** | Split-brain Raft | Quorum 2/3; `node-ctrl-1` líder inicial; health checks en `up.sh` |
| **LDAP multi-master** | Conflictos de réplica | Syncrepl con `refreshAndPersist`; esquema inmutable en bootstrap |
| **R5 Integrador (1 por sensor)** | Sensor caído = sin bloqueo | 2 sensores, espejo cruzado; cada uno bloquea independientemente |
| **Espejo SPAN** | Core caído = sin visibilidad de ese core | Borde espeja a **ambos** sensores; tráfico Norte-Sur siempre visible |
| **War Room** | Corre en switch-borde (único con visibilidad dual) | `MOCK_MODE=1` para desarrollo; no depende de VMs |
| **campus-dhcp** | Conflicto con DHCP estándar ONOS | **No activar** sin desactivar `org.onosproject.dhcp` antes; decisión de equipo |

---

## 6. Referencias cruzadas

| Documento | Qué resuelve |
|-----------|--------------|
| [`DOCS.md`](DOCS.md) | Mapa general, navegación, prioridades OF, playbooks |
| [`01-arquitectura/capa3.md`](../01-arquitectura/capa3.md) | Subredes, VIPs, gateways, routing |
| [`01-arquitectura/dhcp-por-subred.md`](../01-arquitectura/dhcp-por-subred.md) | Generador config `campus-dhcp` |
| [`01-arquitectura/vigilante.md`](../01-arquitectura/vigilante.md) | Árbol, tabla 60/62, detección caída |
| [`01-arquitectura/excepciones-por-sesion.md`](../01-arquitectura/excepciones-por-sesion.md) | API `/excepciones`, panel |
| [`01-arquitectura/meters-por-puerto.md`](../01-arquitectura/meters-por-puerto.md) | `campus-meters` config |
| [`02-despliegue/despliegue-ubuntu.md`](../02-despliegue/despliegue-ubuntu.md) | Guía maestra VMs, Ansible, Docker |
| [`02-despliegue/r5-despliegue.md`](../02-despliegue/r5-despliegue.md) | Sensores IDS paso a paso |
| [`03-estado/estado-vnrt-arch-v2-l3-2026-12-07.md`](../03-estado/estado-vnrt-arch-v2-l3-2026-12-07.md) | Qué está desplegado / qué falta |
| [`infra/ctrl/compose.yml`](../../infra/ctrl/compose.yml) | Definición real del nodo control |
| [`infra/ids/compose.yml`](../../infra/ids/compose.yml) | Definición real del sensor |
| [`infra/ids/topologia.yaml`](../../infra/ids/topologia.yaml) | Topología declarativa para R5 |
| [`overlays/prioridades.yaml`](../01-arquitectura/prioridades.yaml) | Contrato de prioridades OF |
| [`apps/ids/integrador/integrador.py`](../../apps/ids/integrador/integrador.py) | Lógica M09 |
| [`apps/ids/integrador/espejo.py`](../../apps/ids/integrador/espejo.py) | Instalación SPAN |
| [`apps/warroom/server.py`](../../apps/warroom/server.py) | SOC dashboard |

---

**Mantenimiento:** este documento debe actualizarse cuando cambie la topología física, el modelo de despliegue (`infra/`), el contrato de prioridades (`overlays/prioridades.yaml`) o la secuencia de playbooks (`deploy/vnrt/`). Es la especificación técnica de referencia; `DOCS.md` es su índice navegable.