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
| 2. Rol superadmin | **Hecho** (ver addendum más abajo): LDAP, `policy.yaml`, login directo por el portal |
| 3. Panel admin + permisos por usuario | **Hecho** (ver addendum): panel web real, login restringido al grupo superadmin, excepciones por usuario puntual |
| 4. Probar todo eso | 2 y 3 ya tienen tests (ver addendum); falta probar 1 y 6 contra las VM reales |
| 5. Validación visual contra flows reales | **Hecho** (ver addendum): el panel compara flows reales de ONOS contra los esperados de `policy.yaml` |
| 6. Portal + ascenso alumno→profesor | Lo más completo y testeado de los seis; falta desplegarlo en infra real |

**Los puntos 2, 3 y 5 son trabajo desde cero, no "terminar algo a medias".** Los puntos 1 y 6 están casi
listos a nivel de código: lo que falta es desplegar el frontend en `infra/` y probarlo contra las VMs reales
en vez de con `curl`.

## Aviso aparte

El `README.md` raíz del repo describe una estructura vieja (`R1/R2/R5` con `portal_cautivo/` y
`panel_accesos/`) que ya no corresponde a cómo está organizado el repo ahora (`infra/`, `apps/`,
`overlays/`). Puede confundir a cualquiera que lo lea pensando que esas cosas ya existen — vale la pena
actualizarlo o al menos tenerlo presente. **Actualizado** (ver commits de esta misma noche): la sección
`## Estructura` ya refleja `infra/apps/overlays/tests/docs`.

## Addendum (misma noche, después de este documento): rol superadmin, panel y permisos por usuario

Puntos 2, 3 y 5 de la lista de Daniel ya están implementados. Se documenta qué se hizo y por qué, para que
quien siga no tenga que releer el diff completo.

### Punto 2: rol `superadmin`
- `overlays/r1-ldap/ldif/custom/estructura.ldif`: usuario `superadmin01` (cuenta personal, sin MAC/switch/
  puerto, igual que `profesor01`/`02`: administra el sistema, no un equipo de aula) y grupo `superadmin`.
- `overlays/r2-policy/policy.yaml`: `roles.superadmin = {matriz: administrator, tabla: 45}`. **Decisión:**
  reusar la matriz `administrator` (el mismo acceso de red que `soporte`) en vez de crear reglas `rules:`
  nuevas, porque Daniel no pidió un alcance de red distinto para el superadmin — lo que necesita es *otro*
  panel de control (el de administración), no otra matriz de permisos de red. Tabla/VLAN propia (45, no 40)
  para no mezclar sus sesiones con las de soporte y poder distinguirlo si más adelante sí necesita algo propio.
  `portal.grupos.superadmin = superadmin` y se agregó a `portal.login_directo`: entra directo por el portal
  (no está atado a un equipo con 802.1X, como profesor sí lo está).
- `overlays/prioridades.yaml`: `r2.tablas.superadmin = 45` (si no, `test_prioridades.py` falla: es el mapa
  único que debe coincidir con `policy.yaml`).

### Punto 3: panel de administración + permisos por usuario
**Decisión de diseño (la parte no obvia):** el modelo de `policy.yaml` es puramente por **rol** — la tabla de
cada rol se genera entera a partir de `rules:` y es igual para todos los usuarios de ese rol. Para permitir una
excepción a UN usuario puntual sin rehacer ese modelo, se agregó una capa aparte, `permisos_usuario`, en vez de
tocar `rules:`/`flujos_tabla_rol`:

- `overlays/r2-policy/policy.yaml` (o `policy.local.yaml`, el panel escribe ahí): sección opcional
  `permisos_usuario: {usuario_ldap: {servicio: true|false}}`.
- `overlays/r2-policy/policy_tables.py`: `permisos_usuario()` lee esas excepciones; `flujos_permiso_usuario()`
  genera, por cada una, un flujo en la MISMA tabla del rol (coincide con la VLAN de la sesión) pero con
  `ETH_SRC` de esa MAC puntual y prioridad `PRIO_PERMISO_USUARIO = 30500` (sobre `PRIO_ROL = 30000`, para
  ganarle a la regla genérica del rol solo para esa MAC).
- **Por qué un flujo extra y no una tabla aparte:** una excepción solo tiene sentido mientras ese usuario tenga
  sesión en esa MAC — no es una propiedad permanente del switch como el resto de la tabla (`flujos_dispositivo`,
  que `sincronizar()` reenvía cada 15 s). Por eso `policy_mapper.py` los instala y los borra junto con el flujo
  principal de la sesión (`_instalar_permisos_usuario`/`_borrar_flujos_sesion`), en los 7 puntos donde se crea o
  se cierra una sesión (802.1X, portal, ascenso, revocación R5, logout del agente, expiración por tiempo), no
  como parte de `flujos_dispositivo`.
- `apps/onos/policy_mapper/session_manager.py`: `ActiveSession.override_flow_ids` (lista) para poder borrar
  esos flujos extra junto con el principal.
- **Panel real** (`apps/onos/policy_mapper/policy_mapper.py`, sección "PANEL DE ADMINISTRACIÓN", servido en
  `/panel/ui` vía `panel_static/index.html`, SPA sin dependencias/build):
  - `POST /panel/login`: usuario y contraseña contra LDAP, igual que el portal, pero exige que el grupo
    resuelva al rol `superadmin` (403 si no). Devuelve un token (`secrets.token_urlsafe`, en memoria, vence en
    `PANEL_TOKEN_DURACION_S`, 1 h por defecto) — **decisión:** no reusar `PORTAL_TOKEN`/`AGENTE_TOKEN` porque
    esos son secretos compartidos con un servicio de confianza del plano de datos (el portal web, el agente del
    host); aquí entra una PERSONA con su propia credencial, el mismo patrón que ya tenía `/portal/login`.
  - `GET /panel/sessions`, `GET /panel/events`: envuelven los endpoints existentes, exigiendo el token.
  - `GET /panel/permisos`, `POST /panel/permisos/{usuario}`, `DELETE /panel/permisos/{usuario}/{servicio}`:
    gestionan `permisos_usuario`, persistido en `policy.local.yaml` (sobrevive un reinicio, igual que cualquier
    otro override de despliegue) y, si el usuario tiene sesión activa en ese momento, la reinstalan de inmediato
    (`_recargar_politica_y_refrescar_sesion`) — no hace falta reiniciar el mapper, a diferencia de agregar un
    rol nuevo (que sí cambia la forma de una tabla, no solo una excepción puntual).
  - `GET /panel/devices`, `GET /panel/flows/{dpid}`: para el punto 5 (ver abajo).
  - Frontend: `apps/onos/policy_mapper/panel_static/index.html`, una sola página (login + pestañas Sesiones/
    Eventos/Permisos/Validación), JS vanilla sin build, mismo espíritu sin-dependencias que
    `tests/playground/portal_cautivo/server.py` pero sirviéndose desde el propio FastAPI del mapper (tiene
    sentido: a diferencia del portal cautivo, que vive en el plano de datos y habla con el mapper por un
    secreto compartido, el panel es un cliente más de la propia API del mapper, autenticado con su token).

### Punto 5: validación visual contra flows reales
`GET /panel/flows/{dpid}` devuelve, para un switch, los flujos reales en ONOS filtrados al `appId` de R2
(`org.campus.r2`) junto a los que `policy_tables.flujos_dispositivo()` dice que deberían estar según
`policy.yaml` — la misma función que usa `sincronizar()` para instalarlos de verdad, así que "esperado" nunca
se desincroniza de lo que el código realmente instalaría. El panel los muestra lado a lado (pestaña
"Validación visual") para comparar a simple vista en vez de hacerlo a mano por `curl`/`ovs-ofctl`.

### Tests
`overlays/r2-policy/tests/test_policy_tables.py` (funciones puras de `permisos_usuario`/`flujos_permiso_usuario`)
y `apps/onos/policy_mapper/tests/test_permisos_usuario.py` (instalación/borrado junto con la sesión 802.1X y de
portal, login del panel restringido a superadmin, token exigido, crear/borrar una excepción con reinstalación
en caliente, y la comparación de `/panel/flows`). Suite completa (menos `tests/playground/slice`, roto desde
antes de esta sesión por un archivo que falta, no por este cambio): 545 tests, todos en verde.

### Lo que sigue (punto 4, y después 1 y 6)
Falta levantar el panel contra un despliegue real (probar `/panel/login` con LDAP de verdad, no mockeado) y,
más adelante, desplegar el frontend del portal cautivo en `infra/` y correr `slice.py portal` contra las VM —
eso es lo que ya decía este documento para los puntos 1 y 6, sin cambios.
