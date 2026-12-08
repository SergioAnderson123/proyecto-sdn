# Proyecto SDN - Grupo 4 (TEL354, Redes Definidas por Software, PUCP 2026-2)

Solución SDN de seguridad para una red de campus académico:

- **R1:** control de acceso por rol (802.1X/EAP-TLS + MAB como fallback)
- **R2:** restricción de recursos privilegiados (reglas OpenFlow por tablas y roles)
- **R5:** seguridad perimetral (Suricata fuera de banda + integrador hacia ONOS)

Integrantes: Santiago Gabriel Linares Rivera, Mariana Jimena Huertas Oliva, Sergio Anderson Meneses Ramos, Daniel Andres Villalta Rupailla, Aurelio Andre Lam Kau. JP: Nilton Condori.

- Avance 01 (roles del equipo): [`docs/avance-01-roles.md`](docs/avance-01-roles.md)

## Estructura

**Esta es la estructura real de la rama `redesign/arch-v2`.** Si en algún doc viejo ves rutas como `R1/`,
`R2/`, `R5/`, `R1/shared/policy_mapper` o `R2/policy/`, están desactualizadas: todo ese código se movió a
`infra/`, `apps/` y `overlays/` (ver commits "Estructura: ..." en el historial). `R1`/`R2`/`R5` siguen
existiendo solo como nombres informales de los tres requerimientos del curso (control de acceso, restricción
de recursos, seguridad perimetral), no como carpetas.

```
infra/      Un compose por rol de VM, sin fases por requerimiento
  ctrl/                 ONOS, OpenLDAP, Policy Mapper, FreeRADIUS (./up.sh levanta los 3 nodos ctrl-1/2/3)
  ids/                  Los dos sensores IDS (Suricata + integrador + exporter); topologia.yaml describe cores/puertos/NIC
  monitoring/           Prometheus + Grafana de R5 (lee el exporter de cada sensor)
  core/                 sw-core-1/2 en contenedor (equivalente de laboratorio a las VM sw-core-* de VNRT)
  server/               Los "servicios" de la matriz de roles (virtual_library, grade_system, etc.), uno por contenedor
apps/       Código de cada servicio, montado como volumen por su compose en infra/
  onos/policy_mapper/    El Policy Mapper (FastAPI): sesiones, portal, ascenso, Session Manager, eventos
  radius/                FreeRADIUS (raddb)
  ids/                   Integrador hacia ONOS + Suricata; herramientas/ (verificacion y mediciones de R5)
  warroom/               War Room: tablero SOC de R5 (topologia viva, ataques de laboratorio, DROPs e incidentes)
  tablero/               Tablero de alertas y bloqueos de R5 (version simple, anterior al War Room)
overlays/   Configuración/política que se monta sobre los apps de arriba
  r1-ldap/               Estructura LDAP (ldif)
  r2-policy/             policy.yaml, policy_tables.py, portal_auth.py, vigilante.py (reenvío proactivo), tests/
  r5-ids/                Reglas de Suricata (local.rules)
  prioridades.yaml       Mapa único de prioridades OpenFlow entre R1/R2/R5
tests/      Pruebas que no viven junto a su app/overlay
  lab7-r5/               Pruebas unitarias de R5 en bash (Lab 7): r5_01.sh ... r5_06.sh
  playground/            Código de milestones R1/R2/R5 ya retirados del repo (portal_cautivo, agente 802.1X,
                         slice.py, supplicants, mab_vm): no es parte del despliegue real en infra/apps/overlays,
                         pero sigue teniendo pruebas y sirve de referencia/base para retomar esas piezas.
docs/       Entregables, guías de despliegue y bitácoras de avance
```

El Policy Mapper es compartido entre R1 y R2: el código vive en `apps/onos/policy_mapper/`, y la política de
R2 (`policy.yaml`, `policy_tables.py`) en `overlays/r2-policy/`, montada ahí por `infra/ctrl/compose.yml`.

Para desplegar en una VNRT nueva o entender el estado real de cada pieza, ver `docs/` — en particular
`docs/DESPLIEGUE_UBUNTU.md` (guía de despliegue completa) y las bitácoras `docs/AVANCE_*.md` y
`docs/PENDIENTES_*.md` (estado real de lo que falta, por tema y fecha).

## Pila

ONOS (REST 8181, OpenFlow 1.3 en 6653), Open vSwitch, FreeRADIUS, OpenLDAP, Policy Mapper (FastAPI), Suricata (ET Open + `local.rules`), Python 3 + `requests`.

## Levantar el stack (R5, seguridad perimetral)

```
cd infra/ids && ./up.sh      # un sensor IDS (Suricata + integrador); necesita infra/ids/.env (ver .env.example)
```

El integrador (`apps/ids/integrador/integrador.py`) lee `ONOS_URL`, `ONOS_USER`, `ONOS_PASS`, `EVE_PATH`,
`STATE_PATH`, `HOME_NET`, `LISTA_BLANCA`, `CORE_DEVICE`, `P_R5`, `POLL_SEC`, `RECONCILE_SEC`... del entorno
(`infra/ids/.env`, a partir de `infra/ids/.env.example`).

## Administrar R5 desde la terminal (CLI)

```
python3 apps/ids/integrador/r5ctl.py estado               # bloqueos, espejo y últimas alertas
python3 apps/ids/integrador/r5ctl.py bloqueos
python3 apps/ids/integrador/r5ctl.py alertas -n 20
python3 apps/ids/integrador/r5ctl.py bloquear 10.0.1.100 --seg 600
python3 apps/ids/integrador/r5ctl.py desbloquear 10.0.1.100   # falso positivo
```

Usa las mismas variables de entorno que el integrador. Tras `desbloquear`, el integrador olvida la IP en su
próxima reconciliación (`RECONCILE_SEC`, 10 s por defecto) y vuelve a bloquearla si reincide.

## War Room de R5

```
MOCK_MODE=1 python3 apps/warroom/server.py        # simulado, sin tocar ninguna VM  -> http://localhost:8800/
R5_PASS=... python3 apps/warroom/server.py        # modo real (desde switch-borde); ver apps/warroom/README.md
```

Monitoreo opcional: `cd infra/ids && docker compose --profile monitoring up -d exporter` en cada sensor, y
`cd infra/monitoring && docker compose up -d`. Guia de despliegue de los sensores: `docs/R5_DESPLIEGUE.md`.

No subir credenciales al repo: usar variables de entorno.
