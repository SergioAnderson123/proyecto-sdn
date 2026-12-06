# Pendientes del portal, superadmin y panel (lee esto antes de avanzar)

Daniel pidió por WhatsApp (5/12/2026) seis cosas relacionadas al portal cautivo y la administración de roles.
Este documento es el resultado de revisar a fondo `redesign/arch-v2` para saber, de cada una, qué ya está
hecho y qué falta de verdad. Léelo antes de empezar cualquiera de los seis puntos para no repetir trabajo ni
asumir que algo existe cuando en realidad el `README.md` raíz solo lo menciona de forma desactualizada.

## Mapa de dónde vive cada cosa

- **Backend del portal cautivo** (Policy Mapper / FastAPI, el PDP real): `apps/onos/policy_mapper/policy_mapper.py`
  — endpoints `/portal/login`, `/portal/logout`, `/portal/estado`, `/sessions`, `/events`, `/sessions/revoke`,
  `/sessions/logout`. Se despliega de verdad vía `infra/ctrl/compose.yml` (servicio `policy_mapper`, con
  `PORTAL_TOKEN`).
- **Autenticación LDAP/rol/ubicación del portal**: `overlays/r2-policy/portal_auth.py`.
- **Política** (roles, ascenso, cuarentena, grupos LDAP→rol, duración de sesión): `overlays/r2-policy/policy.yaml`
  y helpers en `overlays/r2-policy/policy_tables.py`.
- **Estructura LDAP**: `overlays/r1-ldap/ldif/custom/estructura.ldif`.
- **Frontend HTML del portal** (formulario de login, página de ascenso, sesión activa, logout, TLS):
  `tests/playground/portal_cautivo/server.py`. **Importante:** `tests/playground/README.md` dice textualmente
  que es código de milestones R1/R2/R5 "ya eliminados del repo" que **no forma parte del despliegue real** en
  `infra/apps/overlays`. Confirmado: `infra/ctrl/compose.yml` no define ningún servicio de portal web (solo
  `policy_mapper`); el HTML no se levanta como contenedor en este repo.
- Otro "portal" que aparece en el repo y que NO es este: `infra/server/university_portal/index.html` es solo
  una página mock de **destino** (uno de los servicios del catálogo `services.university_portal`), no el login
  del portal cautivo. No confundir los dos.
- **Tests reales**: `apps/onos/policy_mapper/tests/test_ascenso.py` (ascenso alumno→docente, muy completo),
  `tests/test_session_manager.py`, etc. El frontend HTML tiene sus propios tests
  (`tests/playground/portal_cautivo/test_portal.py`) pero viven en la suite "playground", que el propio repo
  marca como "si algo rompe aquí no bloquea el despliegue".
- **No existe en absoluto**: `apps/panel`, `R2/panel_accesos`, `PANEL_ADMIN.md`, ni ningún directorio de
  "panel" con código real, aunque el `README.md` raíz lo menciona como si existiera.

## Estado de cada punto

### 1. Terminar el portal cautivo
**Hecho:** backend muy maduro — login/logout contra LDAP, cuarentena, ubicación verificada contra ONOS AAA,
expiración de sesión por tiempo, manejo de `PORTAL_TOKEN`, reescritura de tráfico desviado (`portal.desvios`),
HTTPS soportado. Frontend HTML funcional completo (formulario, página "ya conectado", logout), con buena
cobertura de tests (XSS, redirección abierta, TLS).

**Falta:**
- El frontend HTML **no está integrado al despliegue real** (`infra/`): vive en `tests/playground`, que el
  repo marca como descartado/no mantenido al mismo nivel. No hay `compose.yml` que lo levante junto a
  `policy_mapper`, LDAP, RADIUS.
- `docs/DESPLIEGUE_UBUNTU.md` (sección 3d) dice textualmente: **"No se ha ejecutado todavía contra las VM:
  `slice.py portal`, los playbooks y los puertos de confianza solo tienen pruebas unitarias."** — nunca se ha
  corrido en vivo contra la infraestructura real, solo probado con `curl` y por API.
- Pendiente de resolver con control in-band (topología v4, 14 VMs): hoy el agente 802.1X y el portal
  consultan al Policy Mapper por la red de gestión; en la v4 ese tráfico tendría que cruzar el plano de datos
  y R2 debe permitirlo antes de que el host tenga sesión.

### 2. Crear el rol "superadmin"
**No existe en absoluto.** Búsqueda exhaustiva de "superadmin"/"super_admin" en todo el repo (`.py`, `.yaml`,
`.ldif`, `.md`) no arroja ningún resultado.

Lo más cercano:
- `overlays/r2-policy/policy.yaml`: el rol más privilegiado hoy es `soporte` (grupo LDAP `soporteTI`),
  mapeado a `matriz: administrator, tabla: 40`, con acceso total en la matriz `rules`.
- `overlays/r1-ldap/ldif/custom/estructura.ldif`: grupo `soporteTI` con un solo miembro (`support01`).
- `docs/pendientes-entrega-1.md` (punto 5) ya decía desde la entrega 1: "R2: **faltan tablas** para
  Administrativo, Híbrido y **superusuario**" — nunca se implementó.
- No hay ninguna tabla OpenFlow, VLAN, ni entrada de `policy.yaml` reservada para un rol por encima de
  `administrator`/`soporte`.

**Hay que crearlo desde cero**: nuevo grupo LDAP, nueva entrada en `roles:` de `policy.yaml`, nueva tabla
OpenFlow/VLAN, reglas en `rules:`, y decidir cómo entra (802.1X, portal, o ambos).

### 3. Panel de administración (acceso del superadmin + permisos específicos por usuario)
**No existe**, ni como código ni como diseño documentado:
- No hay `apps/panel` ni `R2/panel_accesos` reales (el `README.md` raíz los menciona, pero es
  aspiracional/desactualizado — esos directorios no existen en la estructura real `infra/apps/overlays`).
- No hay `PANEL_ADMIN.md` en `docs/`.
- Lo único que existe en esa dirección son dos endpoints JSON de solo lectura en `policy_mapper.py`:
  `GET /events` (bitácora de accesos) y `GET /sessions` (sesiones activas). Son API, no interfaz visual, y
  son de consulta, no de administración (no dan de alta/baja permisos).
- No hay ningún mecanismo de permisos por usuario individual: todo el modelo de `policy.yaml` es por **rol**
  (y dentro del rol, por VLAN/tabla); no existe granularidad por usuario específico en ningún archivo.

**Hace falta:** (a) un panel web real (HTML/JS) que consuma `/events` y `/sessions` y agregue capacidades de
escritura; (b) autenticación/autorización de ese panel restringida al rol superadmin (que tampoco existe);
(c) un modelo de permisos por usuario (hoy solo hay por rol) — probablemente una tabla nueva tipo
`overrides_usuario` en `policy.yaml` o en LDAP, y lógica en `policy_tables.py`/`policy_mapper.py` para
aplicarla.

### 4. Probar todo eso
Depende enteramente de que 2 y 3 existan primero; hoy no hay nada que probar sobre superadmin/panel.
Lo que sí está bien probado y sirve de referencia de patrón de test:
`apps/onos/policy_mapper/tests/test_ascenso.py`, `test_session_manager.py`, `test_revocacion.py`,
`test_cache_aaa.py`, `test_eapol_puerto.py`, `test_identidad_clonada.py`, `test_logout_agente.py`, y la gran
batería de `overlays/r2-policy/tests/` (469 tests pasando al 2026-12-06). No hay ningún test, ni unitario ni
de integración, para "superadmin" ni "panel".

### 5. Validación visual contra las reglas reales de los switches
**No existe.** No hay ningún HTML/JS en el repo que llame a `GET /onos/v1/flows/<dpid>` (o equivalente) y lo
muestre visualmente. Lo que hay es validación por comandos: `curl`, `sudo ovs-ofctl -O OpenFlow13 dump-flows`,
`GET /onos/v1/...`, todo manual por terminal. `overlays/r2-policy/vigilante.py` expone `GET /salud` y
`GET /estado` con un comentario literal "la lee el panel vía GET /estado", pero ese panel consumidor nunca se
implementó — solo expone el JSON crudo.

**Hace falta:** una vista web nueva que lea `GET /onos/v1/flows/{deviceId}` de ONOS (o los endpoints
`/sessions`, `/events`, `/estado` del Policy Mapper/vigilante) y los muestre comparados contra lo esperado en
`policy.yaml`.

### 6. Todo lo del portal, incluido el ascenso de alumno a profesor
**La parte más madura de las seis.** El ascenso está:
- Implementado en el backend: `policy_mapper.py` función `_validar_ascenso` + lógica en `/portal/login`;
  helpers `puede_ascender`, `roles_de_ascenso`, `rol_de_vlan`, `ascenso_exige_ubicacion` en
  `overlays/r2-policy/policy_tables.py`; tabla `ascenso: {alumno: [docente]}` en `policy.yaml`.
- Documentado como "(implementada)" en `docs/CERTIFICADOS_Y_ESCALABILIDAD.md` (sección 6), con el flujo
  completo y las 4 condiciones de validación (sesión 802.1X previa, rol base puede subir, usuario sin otra
  sesión, ubicación coincide con ONOS AAA).
- Probado exhaustivamente en `test_ascenso.py` (23+ casos).
- Tiene interfaz web (`pagina_ascenso` en `tests/playground/portal_cautivo/server.py`) — pero, igual que en
  el punto 1, **este frontend no está desplegado en `infra/`**, solo probado con `curl`/`portal-curl`
  (`docs/DESPLIEGUE_UBUNTU.md` sección 3d dice explícito: "Es una prueba con curl: los hosts no tienen
  navegador" y "No se ha ejecutado todavía contra las VM").

**Falta:** desplegar el frontend HTML del portal (incluida la página de ascenso) como contenedor/servicio
real en `infra/`, no solo en `tests/playground`; ejecutar `slice.py portal` contra las VMs reales de VNRT;
resolver el pendiente del control in-band (v4) para el tráfico del portal.

## Resumen para decidir por dónde seguir

| Punto | Estado |
|---|---|
| 1. Terminar portal cautivo | Backend ~90% hecho y testeado; frontend existe pero no desplegado en `infra/`, nunca corrido contra VMs reales |
| 2. Rol superadmin | 0% — no existe en ningún archivo. Pendiente desde la entrega 1 |
| 3. Panel admin + permisos por usuario | 0% — no existe código ni diseño real. Solo 2 endpoints JSON de solo lectura. Permisos solo por rol, nunca por usuario |
| 4. Probar todo eso | No se puede probar lo que no existe (2 y 3) |
| 5. Validación visual contra flows reales | 0% — no existe ninguna interfaz web que lea `/onos/v1/flows` |
| 6. Portal + ascenso alumno→profesor | Lo más completo y testeado de los seis; falta desplegarlo en infra real |

**Los puntos 2, 3 y 5 son trabajo desde cero, no "terminar algo a medias".** Los puntos 1 y 6 están casi
listos a nivel de código: lo que falta es desplegar el frontend en `infra/` y probarlo contra las VMs reales
en vez de con `curl`.

## Aviso aparte

El `README.md` raíz del repo describe una estructura vieja (`R1/R2/R5` con `portal_cautivo/` y
`panel_accesos/`) que ya no corresponde a cómo está organizado el repo ahora (`infra/`, `apps/`,
`overlays/`). Puede confundir a cualquiera que lo lea pensando que esas cosas ya existen — vale la pena
actualizarlo o al menos tenerlo presente.
