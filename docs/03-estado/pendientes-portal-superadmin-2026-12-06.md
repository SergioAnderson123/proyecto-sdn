# Pendientes del portal, superadmin y panel (lee esto antes de avanzar)

> **Superado desde entonces:** este documento es una foto del 6-dic. Desde esa fecha `apps/panel` se construyó
> de verdad (ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md` y `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md` §6
> bis/ter/quater), así que las afirmaciones de «no existe `apps/panel`» de abajo ya no son ciertas. Se deja el
> documento tal cual por su valor histórico de qué faltaba y por qué.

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

**Actualizado (8-dic-2026):** Dani se encarga de los puntos 2, 3 y 5 (rol superadmin, panel admin y la
validación visual contra flows reales) — ya están hechos a nivel de código y el despliegue/verificación en
vivo de esos tres queda de su lado, no de este hilo de trabajo. Lo que sigue aquí es 1, 4 y 6: el portal
cautivo y el ascenso alumno→profesor, probados de punta a punta contra las VM reales (no solo `curl`).

| Punto | Estado | De quién |
|---|---|---|
| 1. Terminar portal cautivo | Backend ~90% hecho y testeado; hoy (8-dic) se apuntó `r1-portal` a ctrl-2 y se confirmó que responde en vivo (`200`/`200`), pero falta un login real de punta a punta | Este hilo |
| 2. Rol superadmin | Hecho a nivel de código (ver addendum 2); despliegue/verificación en vivo | **Dani** |
| 3. Panel admin + permisos por usuario | Hecho a nivel de código (ver addendum 2); despliegue/verificación en vivo | **Dani** |
| 4. Probar todo eso | 2 y 3 ya tienen tests y las prueba Dani en vivo; falta probar 1 y 6 contra las VM reales | Este hilo (1 y 6) / Dani (2 y 3) |
| 5. Validación visual contra flows reales | Hecho: el panel de Dani compara flows reales de ONOS contra los esperados de `policy.yaml` | **Dani** |
| 6. Portal + ascenso alumno→profesor | Lo más completo y testeado de los seis a nivel de código; falta probarlo contra las VM reales | Este hilo |

## Aviso aparte

El `README.md` raíz del repo describe una estructura vieja (`R1/R2/R5` con `portal_cautivo/` y
`panel_accesos/`) que ya no corresponde a cómo está organizado el repo ahora (`infra/`, `apps/`,
`overlays/`). Puede confundir a cualquiera que lo lea pensando que esas cosas ya existen — vale la pena
actualizarlo o al menos tenerlo presente. **Actualizado** (ver commits de esta misma noche): la sección
`## Estructura` ya refleja `infra/apps/overlays/tests/docs`.

## Addendum (misma noche, después de este documento): primera versión de superadmin/panel/permisos

La primera pasada de los puntos 2, 3 y 5 (resumida más abajo bajo "versión v1, reemplazada") reusaba la matriz
de `administrator` para el superadmin, entraba por el portal y guardaba los permisos puntuales como
`permisos_usuario: {usuario: {servicio: true|false}}`. **Ese diseño se reemplazó por completo** (ver el
siguiente addendum) tras la revisión del equipo: no se llegó a desplegar ni a dar por bueno, así que no hay
nada de la v1 corriendo en vivo que haya que migrar.

## Addendum 2 (6/12/2026): se adopta el diseño de `topologia14-deploy`, no el de la v1

Daniel avisó por WhatsApp que esta rama (`redesign/arch-v2`) se había quedado atrás de `topologia14-deploy` en
varios puntos (LLDP, el propio superadmin/panel, apps ONOS de DHCP/meters/ARP, los playbooks de despliegue, el
tamaño del mapper y su cobertura de tests). Gabriel decidió **seguir en `redesign/arch-v2`** (es la rama con el
estado real del VNRT) pero portar a ella lo útil y ya validado de `topologia14-deploy`. Se revisó a fondo esa
rama y se encontraron 3 contradicciones directas con la v1 de este mismo documento; Gabriel resolvió las tres:
adoptar la matriz/acceso del superadmin de `topologia14-deploy`, reemplazar `permisos_usuario` por su
`excepciones.py` (más maduro: límites, expiración, roles elegibles), y mantener el login del panel con LDAP +
token tal como estaba (no el panel sin login de `topologia14-deploy`).

### Rol `superadmin`: matriz propia, 802.1X con equipo dedicado (no el portal)
- `overlays/r2-policy/policy.yaml`: `roles.superadmin = {matriz: superadmin, tabla: 45}` — matriz **PROPIA**,
  no la de `administrator`. **Por qué:** si se reusara la de soporte, un cambio futuro a los permisos de soporte
  afectaría también al superadmin sin querer, y soporte heredaría el panel sin haberlo decidido. La matriz
  `superadmin` duplica cada servicio que tiene `administrator` (mismas filas en `rules:`) y agrega, exclusivo,
  `admin_panel` (nuevo servicio, `10.0.0.50:8480`).
- El superadmin **ya no entra por el portal**: se quitó de `portal.grupos` y de `portal.login_directo`. Entra
  por 802.1X como UN equipo dedicado, igual que `alumno01`/`support01` — no por el usuario y clave de una
  persona. Se eligió este diseño (de `topologia14-deploy`) sobre el de la v1 (persona + portal) porque el
  equipo da un anclaje físico (MAC, switch, puerto) que el portal no puede verificar.
- `overlays/r1-ldap/ldif/custom/estructura.ldif`: el usuario `superadmin01` (cuenta personal) y su grupo de la
  v1 se reemplazaron por una **plantilla comentada** (usuario `uid=<equipo>` + grupo `cn=superadmin`, igual
  patrón que el resto de equipos): el equipo real todavía no se elige en el VNRT. **La v1 nunca llegó a
  aplicarse en vivo** (ningún `ldapadd` contra ctrl-2) — confirmarlo con Gabriel si hay dudas.
- `apps/onos/policy_mapper/policy_mapper.py`: `rol_de_802_1x()` (portada de `topologia14-deploy`) resuelve el
  rol de una sesión 802.1X contra `policy.yaml` por coincidencia EXACTA, en vez del `if "docente" in rol /
  elif "alumno" / elif "soporte" / else: rechazar` que había antes. **Por qué este cambio es necesario, no
  cosmético:** con el `if` viejo, cualquier rol que no fuera esos tres (como `superadmin`) se rechazaba con
  "Rol sin acceso autorizado" aunque estuviera bien en LDAP/RADIUS/`policy.yaml` — era la única razón por la
  que el superadmin nunca podría haber entrado por 802.1X. `ROLES_SOLO_PORTAL = ("invitado",)` excluye al
  invitado aunque figure en `roles` (sigue entrando solo por el portal).

### Permisos por cuenta puntual: `excepciones.py` reemplaza a `permisos_usuario`
`excepciones.py` (portado de `topologia14-deploy`, con tests propios) resultó más maduro que la v1: límites
(`MAX_SERVICIOS_POR_USUARIO=3`, `MAX_USUARIOS=10`), expiración (`hasta`, hasta `MAX_DIAS_HASTA=90` días),
`no_excepcionables` (servicios que nunca se abren por excepción, `network_management` por defecto) y, sobre
todo, **restringido por rol** (`roles: [docente]` por defecto): una excepción es para una PERSONA (un
profesor), nunca para la identidad de un equipo (`alumno01`). Vive en `excepciones.yaml` junto a `policy.yaml`
(no se versiona; variable de entorno `EXCEPCIONES_PATH` para pruebas). Se adaptó un solo detalle al portarla:
`flujos_excepcion()` llama a `policy_tables._salida(politica, dpid)` (dos argumentos) en vez de la firma de un
argumento de `topologia14-deploy`, porque esta rama ya tiene el reenvío proactivo por switch que no existía
cuando `topologia14-deploy` se separó.

`apps/onos/policy_mapper/session_manager.py`: `ActiveSession.excepcion_flow_ids` (antes `override_flow_ids`).
`policy_mapper.py`: `_instalar_excepciones`/`_borrar_flujos_sesion` instalan y retiran esos flujos junto con el
de sesión en los mismos puntos de siempre (802.1X, portal, ascenso, revocación R5, logout del agente,
expiración por tiempo). `/panel/permisos/*` (el `true/false` por servicio de la v1) se reemplazó por
`/panel/excepciones/*` (lista de servicios + motivo + fecha, acorde al nuevo modelo): `GET`, `POST` (reemplaza
la entrada entera, valida con `excepciones.validar(alta=True)`, 400 con todos los errores si no pasa), `DELETE`.

### Bug encontrado y corregido al portar: el login del panel se había quedado sin forma de resolver "superadmin"
`POST /panel/login` seguía usando `portal_auth.rol_de_grupos(POLITICA, grupos)`, que lee `portal.grupos` — pero
`superadmin` se quitó justamente de esa tabla (ya no usa el portal). Sin arreglo, **nadie habría podido entrar
al panel**: el login LDAP+token que Gabriel pidió mantener habría quedado roto por un efecto colateral del
cambio de acceso del superadmin. Se agregó una tabla propia, decimal de `portal.grupos`: `panel.grupos:
{superadmin: superadmin}` en `policy.yaml`, y `portal_auth.rol_de_panel()` (mismo patrón que `rol_de_grupos`,
pero sobre `panel.grupos`). Reusa el mismo grupo/equipo LDAP `superadmin` que ya existe como plantilla para
802.1X — no hace falta ninguna cuenta ni grupo LDAP nuevo, porque ese equipo, según su propio comentario en
`estructura.ldif`, "es el único que entra al panel".

### Apps ONOS portadas (DHCP, meters, ARP): código presente, SIN activar
Se portaron `campus-dhcp`, `campus-meters` y `gateway-arp` (Maven completo, tests JUnit, `.oar` compilado,
`README.md` propio) desde `topologia14-deploy:R2/onos-app/*` a `apps/onos/{campus-dhcp,campus-meters,
gateway-arp}/`. Detalle completo y la decisión pendiente (si `campus-dhcp` debe reemplazar la app DHCP nativa
de ONOS que `infra/ctrl/up.sh` ya configura) en `apps/onos/README_CAMPUS_APPS.md` — **no están conectadas a
`infra/ctrl`**; activar `campus-dhcp` sin resolver antes ese conflicto duplicaría el servicio DHCP. Tampoco se
portaron los scripts `generar_config_dhcp.py`/`generar_config_meters.py`/`generar_config_gateway_arp.py` ni los
playbooks de `R1/deploy/topologia14` (86 archivos) que instalarían/activarían estas apps de verdad — queda
pendiente como tarea aparte, más grande, para cuando el equipo decida activarlas.

### Tests
Reemplaza a `apps/onos/policy_mapper/tests/test_permisos_usuario.py` (borrado):
`apps/onos/policy_mapper/tests/test_excepciones_y_panel.py` — `rol_de_802_1x()` (incluye que no haga match por
subcadena), el superadmin autenticando por 802.1X y el invitado rechazado, instalación/retiro de flujos de
excepción junto con la sesión (802.1X vía portal con ascenso, logout, reinstalación en caliente desde el
panel), y `/panel/login` + `/panel/excepciones/*` (login restringido al grupo superadmin vía `panel.grupos`,
alta inválida con 400 y todos los errores, baja, 401 sin token). `overlays/r2-policy/tests/test_policy_tables.py`
agrega los tests puros de la matriz/tabla propia del superadmin, de `excepciones.yaml` fusionado en
`cargar_politica()`, y de la tabla `panel.grupos` separada de `portal.grupos`. `apps/onos/policy_mapper/
tests/test_ascenso.py` se corrigió (`login_directo == {"invitado"}`, ya no incluye `superadmin`). Suite
completa (`overlays/r2-policy/tests apps/onos/policy_mapper/tests tests/test_prioridades.py`): 364 tests;
todo el repo menos `tests/playground` (roto desde antes de esta sesión): 500 tests, todos en verde.

### Lo que sigue
- Decidir con el equipo qué equipo físico del VNRT es el superadmin (LDAP, MAC, switch, puerto) — hoy es una
  plantilla comentada, a propósito, igual que en `topologia14-deploy`.
- Decidir si/cuándo activar `campus-dhcp`/`campus-meters`/`gateway-arp` contra `infra/ctrl` (ver conflicto DHCP
  arriba) y portar `generar_config_*.py` + los playbooks de `R1/deploy/topologia14`.
- Punto 4 (probar todo contra un despliegue real, no mockeado) y, después, los puntos 1 y 6 (desplegar el
  frontend del portal cautivo en `infra/`, correr `slice.py portal` contra las VM reales) — sin cambios desde
  la primera versión de este documento.
- **Nuevo (6/12/2026, bloqueante para el punto 4): el LDAP real de ctrl-1 y ctrl-2 no tiene cargada la base**
  (ver "Hallazgo: LDAP sin bootstrapear" más abajo) — hay que resolver esto antes de poder probar nada contra
  LDAP real.

## Hallazgo (6/12/2026): el LDAP real de ctrl-1 y ctrl-2 no tiene cargada la base `dc=example,dc=org`

**Superado (7/12/2026):** confirmado por Daniel (equipo de `topologia14-deploy`) que la arquitectura real es
**ctrl-2 único** — ctrl-1 y ctrl-3 no se usan — y que el LDAP de ctrl-2 **sí** tiene la base cargada (7 usuarios,
4 grupos de `estructura.ldif`; ver `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md` §8). El hallazgo de abajo
queda como referencia histórica de ctrl-1/ctrl-3, que ya no aplica al despliegue real.

Al revisar si la vieja entrada de `superadmin01` (la de la v1, ya reemplazada en el repo por la plantilla
comentada) había llegado a aplicarse en vivo con `ldapadd`, se encontró algo más serio: **no es que esa
entrada exista y haya que corregirla — es que el directorio LDAP de ctrl-1 y ctrl-2 está vacío, ni siquiera
tiene creada la base**. Esto es anterior a esta sesión (nada de lo portado hoy lo causó) y no depende de qué
rama esté activa.

**Evidencia** (contenedor `ldap`, imagen `osixia/openldap:1.5.0`, ver `infra/ctrl/compose.yml`):
- `sudo docker exec ldap ldapsearch -x -LLL -b "dc=example,dc=org" "(objectClass=*)"` devuelve `No such object
  (32)` en **ctrl-1 y en ctrl-2** — ni siquiera el objeto raíz de la base existe (no es que esté vacía de
  usuarios, es que la base misma no se creó).
- `sudo docker exec ldap ldapsearch -x -LLL -b "" -s base namingContexts` sí devuelve `dc=example,dc=org`: el
  `slapd` tiene ese sufijo configurado, pero el LDIF de bootstrap (`overlays/r1-ldap/ldif/custom/estructura.ldif`,
  montado en `/container/service/slapd/assets/config/bootstrap/ldif/custom`) nunca se aplicó.
- En ctrl-1, `infra/ctrl/ldap-data` (el volumen de datos de OpenLDAP) solo tiene un `README.txt` de 32 bytes,
  con fecha **27 de noviembre de 2026** — ningún archivo real de base de datos. En ctrl-2 esa carpeta ni
  siquiera existe en la ruta esperada.
- `node-ctrl-3` no se pudo revisar directamente: el puerto SSH reenviado (5803, ver `docs/Table_IP_Ports_VNRT.pdf`)
  no deja entrar (la conexión se cierra o se queda colgada), aunque la VM sí responde `ping` por la red de
  gestión (192.168.201.3) desde el switch-borde — la VM está viva, el problema es puntual del reenvío SSH o
  del `sshd` ahí. Queda sin confirmar si ctrl-3 tiene el mismo problema de LDAP, pero con ctrl-1 y ctrl-2 ya
  iguales no hay razón para pensar que sea distinto.

**Por qué importa:** con la base sin crear, ni el 802.1X (RADIUS contra LDAP) ni el portal cautivo ni el login
del panel pueden autenticar a NADIE contra el LDAP real en ctrl-1/ctrl-2 ahora mismo — todo lo probado hasta
hoy fue con tests unitarios (LDAP mockeado), nunca contra el directorio real.

**Pendiente, sin tocar nada en vivo todavía:** preparar y correr (con OK explícito, LDAP en vivo) el `ldapadd`
de `estructura.ldif` en ctrl-1 — y confirmar antes si esto es intencional (¿nunca se corrió el bootstrap a
propósito?) o si es un volumen de datos viejo/corrupto que conviene limpiar primero.

## Hallazgo y fix (8/12/2026): el portal cautivo ya estaba desplegado, pero apuntaba a la arquitectura vieja

Al retomar el plan de "portar el portal cautivo" se encontró que **ya está desplegado en vivo** en el `server`
(`r1-portal.service`, `/opt/portal/server.py`) — no hacía falta construir nada nuevo. El código ahí es incluso
**más nuevo** que la copia de `tests/playground/portal_cautivo/server.py` de este repo: ya manda al mapper la IP
de origen de la conexión para identificar clientes de capa 3 (`docs/NOTA_PORTAL_MAC_POR_IP.md`, de
`topologia14-deploy`), lo mismo que ya se portó al lado del mapper (`portal_auth.mac_de_ip`/`elegir_mac`).

**El problema:** ese servicio seguía apuntando a la arquitectura de 3 nodos de antes de pasar a ctrl-2 único,
y a la IP vieja del server:
- `MAPPER_URL=http://192.168.201.254:5000` (el gateway HA del clúster) en vez de ctrl-2 (`192.168.201.2:5000`).
- `PORTAL_IP=10.0.0.10` en vez de `10.0.0.60`, la que `overlays/r2-policy/policy.yaml` (`portal.ip`) ya declara.
- `PORTAL_PUERTOS=8443,8083` en vez de `8080,8083` (el puerto del desvío, 8083, ya coincidía).

Nadie lo había actualizado al mover la arquitectura a ctrl-2 único porque el `server` lo administra
`topologia14-deploy` (otra rama, otro checkout: `R1/deploy/topologia14/portal_actualizar.yml` solo reemplaza
`server.py`, no sus variables de entorno) y no hay ningún playbook ahí que las fije — probablemente se
instaló a mano en algún momento y quedó con los valores del momento en que se instaló.

**Fix aplicado (con el OK explícito de Gabriel en el chat, verificado antes y después con el medidor de
tormenta de `docs/ESTADO_VNRT_ARCH_V2_L3_2026-12-07.md` §8 — sin cambio, ~1.2 pps):** se editaron las tres
líneas `Environment=` de `/etc/systemd/system/r1-portal.service` a mano por SSH (sin pasar por ningún
playbook, para no ampliar el cambio más de lo necesario) y se reinició el servicio. No se tocó LDAP, RADIUS
ni el mapper — solo el proceso del portal. Verificado: escucha en `10.0.0.60:8080` y `:8083`, y
`GET /portal/estado` contra `http://192.168.201.2:5000` responde `200`.

**Pendiente:** llevar este mismo fix a un playbook de `topologia14-deploy` (o al menos documentarlo ahí) para
que un redeploy futuro de `r1-portal` no vuelva a los valores viejos; y traer la versión más nueva de
`server.py` (con la identificación por IP de capa 3) a `tests/playground/portal_cautivo/` en este repo, ya
que hoy la copia de aquí está desactualizada respecto a la que realmente corre.

### Fix llevado al playbook (9/12/2026): `portal_actualizar.yml` ya fija `Environment=` en cada corrida

Se agregó un bloque nuevo y aditivo al inicio de `R1/deploy/topologia14/portal_actualizar.yml` (de
`topologia14-deploy`, commit `6778682`) que usa `lineinfile` para fijar las tres líneas `Environment=`
(`MAPPER_URL=http://192.168.201.2:5000`, `PORTAL_IP=10.0.0.60`, `PORTAL_PUERTOS=8080,8083`) del
`r1-portal.service`, con `daemon_reload` solo si algo cambió. No se tocó `hosts/portal.yml` (el playbook
pesado de provisión inicial, con sus propios defaults viejos de `controller_ip`) ni el resto del archivo —
por el pedido de Dani (vía WhatsApp) de no reemplazar lo que ya funciona, solo comparar/actualizar.

Probado en vivo en switch-borde con `PLAYBOOK=portal_actualizar.yml ./lanzar.sh -e accion=actualizar`:
las tres tareas nuevas corrieron (`changed`, porque todavía tenían los valores de 3-nodos de antes del fix a
mano del 8/12), y el chequeo final pasó de `https://10.0.0.10:8443/ -> 000` a `https://10.0.0.60:8080/ -> 200`,
con el log del servicio confirmando `mapper http://192.168.201.2:5000`. Queda resuelto: un redeploy futuro de
`r1-portal` (vía este playbook) ya no va a volver a los valores viejos.

### Punto 2 (9/12/2026): ya estaba hecho, solo faltaba confirmarlo

Al revisar, `tests/playground/portal_cautivo/server.py` ya es byte-idéntico al que corre en vivo
(`R2/portal_cautivo/server.py` de `topologia14-deploy`) — lo trajo el commit `cb86cd3`
("porta de topologia14-deploy el server.py y los tests mas nuevos") de este mismo repo, de antes de este
hilo. Se corrieron las 32 pruebas de `test_portal.py`: todas pasan. No había nada que actualizar ni commitear.

## Hallazgo y fix (8/12/2026, mismo día): `portal.switches` tenía un DPID de prueba, ningún switch real dejaba pasar a la cuarentena hacia el portal

Al intentar la prueba end-to-end del punto 1 (invitado entra directo), `h2-alumno` en cuarentena (sin sesión
802.1X) no lograba ni abrir TCP contra `10.0.0.60:8080` (`nc` y `curl` daban timeout, no 401 ni nada de la
app — el problema era de red, no de credenciales).

**Causa:** `overlays/r2-policy/policy.yaml` → `portal.switches` tenía `["of:0000000000000001"]`, un DPID de
prueba de Mininet que no existe en la VNRT real. `policy_tables.flujos_portal()` solo instala el flujo que
deja pasar ARP y TCP hacia el portal en los switches que figuran en esa lista — como ninguno de los switches
de acceso reales (`sw-acc-1`/`sw-acc-2`) estaba ahí, ese flujo **nunca se instaló en ningún switch real**.
`policy.local.yaml` (lo que sí manda en vivo en ctrl-2) no sobreescribe `portal.switches`, solo `trusted` y
`reenvio`, así que esto venía así desde antes de esta sesión — no es algo que el fix de `r1-portal` de hoy
haya causado.

**Fix:** `portal.switches` ahora trae los DPID reales de `sw-acc-1` (`of:0000e6925d87354b`) y `sw-acc-2`
(`of:0000766a0c84c741`) — los únicos switches de acceso con usuarios 802.1X/portal (los core y el borde son
solo troncales). Cuatro tests de `overlays/r2-policy/tests/test_policy_tables.py` dependían, por casualidad,
de que el DPID de prueba `S1` coincidiera con el valor real de `policy.yaml`; se desacoplaron con
`monkeypatch.setitem(pol["portal"], "switches", [S1])` para que no vuelva a pasar lo mismo si cambia otra vez.

**Aplicado en vivo (8-dic-2026):** `git pull` en ctrl-2 + `infra/ctrl/deploy_mapper_preserving_sessions.sh`
(conservó la única sesión activa) + `POST /policy/sync` forzado — el sync automático de 15 s no bastó (ver
siguiente hallazgo sobre por qué); forzado, instaló 57 flujos nuevos en `sw-acc-1` y `sw-acc-2`. Confirmado
con una lectura de `GET /onos/v1/flows` que el flujo ARP+portal de tabla 0 **sí** quedó en ambos switches.

## Hallazgo (8/12/2026, mismo día): la MAC virtual del portal nunca llega a tener ruta en la tabla 60 (reenvío proactivo)

Con el flujo de tabla 0 ya instalado en los switches de acceso reales, la prueba end-to-end seguía fallando:
desde `h2` (en cuarentena), tanto `nc -zv 10.0.0.60 8080` como un login real seguían dando timeout — no 401,
no rechazo de la app, directamente nada responde.

**Causa:** con `reenvio: proactivo` activo (`policy.local.yaml`, los 5 switches en tabla 60), el flujo de
tabla 0 del portal no entrega el paquete por `OUTPUT NORMAL` (flooding L2) — hace `GOTO TABLE 60`, la tabla
de árboles unicast que calcula e instala **el vigilante de capa 3** (`topologia14-deploy`,
`68_vigilante_capa3_servicio.yml`), a partir de las MAC que aprende viendo tráfico real. La MAC del portal
(`02:00:00:00:00:60`, `portal.mac` en `policy.yaml`) es **virtual**: ningún NIC real la transmite nunca, así
que el vigilante no tiene forma de "aprenderla" — nunca le calcula una ruta. Se confirmó leyendo
`GET /onos/v1/flows/<dpid>` de `sw-acc-1` y `sw-acc-2`: cero entradas en tabla 60 que mencionen esa MAC.

**Por qué no es un bug de R2-policy, y por qué no se tocó nada:** `policy_tables.flujos_portal()` hace su
parte (tabla 0: deja pasar ARP y TCP hacia el portal) y confía en que algo más abajo (tabla 60) ya sepa cómo
entregarlo — eso es responsabilidad del vigilante, que vive en `topologia14-deploy`, no en este repo. Arreglar
esto a ciegas (agregando una ruta estática desde R2-policy, o tocando el vigilante) sin que el equipo que lo
mantiene lo sepa podría chocar con cómo calculan los árboles o con otra ruta que ya exista. **Gabriel decidió
documentarlo y preguntarle a Dani/al equipo del vigilante antes de proponer un fix.**

**Pendiente:** decidir con el equipo si el vigilante debe recibir una ruta estática para `portal.mac` (sabe
en qué switch/puerto cuelga el server), o si `policy_tables` debe inyectar esa ruta directamente en tabla 60
como parte de sus propios flujos del portal, sin depender del vigilante para esta MAC en particular.

### Afinado del diagnóstico (8/12/2026, mismo día): no es solo la MAC virtual — el server entero no tiene
### ninguna ruta en tabla 60 en los switches de acceso

Al revisar cómo son las rutas reales en tabla 60 (para no proponer un fix a ciegas) se encontró que el
mecanismo correcto YA existe y está bien configurado, pero no está produciendo ningún resultado:

- `R2/policy/hosts_fijos.py` (`topologia14-deploy`) está pensado exactamente para esto: hosts que ONOS no
  aprende solo (su propio docstring dice "el server con sus dos tarjetas, el portal").
- `/etc/vigilante/hosts_fijos_capa3.json`, en vivo en ctrl-2, **coincide exactamente** con
  `overlays/r2-policy/planes/hosts_fijos_capa3.json` de este repo: declara al host `server`
  (`fa:16:3e:92:d3:e6`, `device: core-1`, `port: 5`) con `ip: 10.0.0.10` y `ips: [10.0.0.40, 10.0.0.50,
  10.0.0.60]` — el `.60` del portal ya está ahí. No es un problema de sincronización del archivo.
- `systemctl show vigilante-capa3 -p ExecStart` confirma que el servicio corre activo, apuntando a ese mismo
  archivo (`--hosts-fijos /etc/vigilante/hosts_fijos_capa3.json`) y con `--aplicar`.
- Aun así, `GET /onos/v1/flows/<dpid>` de `sw-acc-1` y `sw-acc-2` no tiene **ninguna** entrada en tabla 60 que
  mencione ninguna de las 4 IPs del server (`10.0.0.10`, `.40`, `.50`, `.60`), ni por selector ni por
  treatment. No es un problema específico del portal ni de su MAC virtual: el vigilante no está instalando
  NINGUNA ruta hacia el server en tabla 60 de los switches de acceso, a pesar de tenerlo declarado
  correctamente como host fijo.

Esto descarta la hipótesis de "la MAC virtual nunca se aprende" como única causa (aunque sigue siendo cierta
para esa MAC en particular) y apunta a algo más general en cómo el vigilante calcula o instala rutas para
hosts fijos con varias IPs (`ips`) en los switches de acceso — justo el tipo de cosa que solo el equipo que
mantiene `vigilante.py`/`recalculo.py`/`capa3.py` puede diagnosticar con certeza. Reporte enviado a Dani
actualizado con este detalle.

### Segundo afinado (8/12/2026, mismo día): la entrega en core-1 SÍ existe; el corte está en el camino
### acceso → core-1 para un host en cuarentena (VLAN 99)

Se revisó `GET /onos/v1/flows/<dpid>` de `core-1` (no solo los switches de acceso) y la tabla 60 de core-1
**sí tiene** la regla de entrega correcta para las 4 IPs del server, incluida `10.0.0.60` (prioridad 160,
`ETH_DST=<MAC del gateway> + IPV4_DST=10.0.0.60/32` → reescribe a la MAC real del server y sale por el
puerto 5). El mecanismo de `hosts_fijos_capa3.json` funciona exactamente como debería en el destino.

Revisando `capa3.py`/`plan_capa3.json` (plan en vivo): la subred `servicios` (10.0.0.0/24, donde caen las 4
IPs del server) cuelga de `core-1`, y los switches de acceso (`acc-1`/`acc-2`, fuera del `--nucleo
core-1,core-2,borde`) solo llevan una regla genérica "hacia arriba" (`PRIO_SUBIDA`, prioridad 120:
`IN_PORT=<puerto de acceso>, ETH_DST=<MAC del gateway>` → sale hacia la raíz) — ya confirmada presente en
`sw-acc-2`. Para que esa regla aplique, el host tiene que mandar el paquete con `ETH_DST` ya puesto a la MAC
del gateway (`02:00:5E:00:00:FE`), lo cual depende de que su ARP al gateway se resuelva bien. El ARP del
gateway en el diseño de capa 3 es estático (`capa3.py` línea 12: "PENDIENTE verificarlo en vivo") y, según
`plan_arboles.py`/`R2/onos-app/gateway-arp`, probablemente lo contesta una app de ONOS separada, no un flujo
del vigilante.

**Sospecha concreta:** el host que hace la prueba está en **cuarentena** (VLAN 99, `policy_tables.py`), un
caso que el ARP del gateway o la app `gateway-arp` podría no estar contemplando (un host sin sesión 802.1X
pidiendo resolver su gateway para poder llegar al portal). Esto cruza la frontera entre R2-policy (la
cuarentena) y el vigilante/`gateway-arp` (el ARP del gateway) — no se puede aislar más sin capturar tráfico
real (tcpdump en el puerto de acceso o en el troncal) para ver si el host recibe la respuesta ARP del
gateway y con qué contenido. Reporte enviado a Dani actualizado con este detalle; no se tocó nada en vivo.

### Causa real y fix (8/12/2026, mismo día): `policy.local.yaml` tenía su propia sección `portal:` con
### los valores VIEJOS, y sobreescribía a `policy.yaml` por completo

Las dos hipótesis de arriba (MAC virtual / vigilante) eran **pistas falsas** — se dejan documentadas porque
el camino para llegar a la causa real fue necesario para descartarlas, pero el problema nunca estuvo en el
vigilante ni en el cálculo de tabla 60. Con tráfico real (tcpdump en `h2` y contadores de flujo en ONOS) se
confirmó que el SYN de `h2` sí sale bien, ARP resuelto, pero nunca llega a la regla de entrega — porque esa
regla simplemente no se generaba.

**Causa:** `policy.local.yaml` (no versionado, vive junto a `policy.yaml` en ctrl-2) tenía su propia sección
`portal:` completa:
```yaml
portal:
  ip: 10.0.0.10
  mac: "fa:16:3e:92:d3:e6"
  puerto: 8443
  switches: [...]
  desvios:
    - {ip: 10.0.0.40, mac: "fa:16:3e:92:d3:e6", tcp: 8003, puerto_portal: 8083}
```
Esto sobreescribía POR COMPLETO la sección `portal:` de `policy.yaml` (ip/mac/puerto/desvios, no solo
`switches` como se creía). Los valores eran los de ANTES del fix a `r1-portal.service` de hoy mismo
(`10.0.0.10:8443`, el gateway HA viejo): quedó huérfana cuando se corrigió `r1-portal.service` a
`10.0.0.60:8080`, y nadie volvió a tocar este archivo. Resultado: la red dejaba pasar tráfico de cuarentena
hacia `10.0.0.10:8443`, pero el portal real escucha en `10.0.0.60:8080` — nunca se iban a encontrar, sin
importar nada de la tabla 60 ni el vigilante.

**Trampa adicional encontrada al aplicar el fix:** `sudo docker compose up -d policy_mapper` **no reinicia
el proceso si compose no detecta un cambio en la definición del servicio** — y editar un archivo dentro de
un volumen montado (`overlays/r2-policy`) no cuenta como cambio para docker compose. Varios intentos de
`up -d` dejaron corriendo el mismo proceso de siempre (con la política vieja ya cargada en memory,
`POLITICA` es module-level) sin error visible. Hace falta `--force-recreate` (o `docker restart
policy_mapper`) para que el proceso relea `policy.yaml`/`policy.local.yaml` del disco.

## Revisión de conflictos entre ramas antes del viernes (9/12/2026)

Simulación de solo lectura (`git merge-tree --write-tree`, no toca ningún branch ni working tree) de las
3 ramas, desde `proyecto-sdn` (checkout de `integracion/r2-r5`):

- **`integracion/r2-r5` × `redesign/arch-v2`**: **limpio, sin conflictos.**
- **`integracion/r2-r5` × `topologia14-deploy`**: **limpio, sin conflictos.**
- **`redesign/arch-v2` × `topologia14-deploy`** (directo, sin pasar por `integracion/r2-r5`): ~230
  "conflictos" reportados, pero casi todos son ruido esperado por la reorganización de carpetas de
  `redesign/arch-v2` (commit `b309403`, "Purga R1/R2/R5": movió `R1/R2/R5/overlays` viejos a
  `apps/`, `overlays/`, `infra/`, `tests/playground/`) — 199 "file location" + 14 "modify/delete" +
  1 "directory rename split", todos del mismo archivo en rutas distintas, no de lógica.
  Los conflictos **reales** (contenido o archivo nuevo duplicado) son solo 16:
  - Contenido (10): `.gitignore`, `README.md`, `apps/ids/integrador/espejo.py`,
    `apps/ids/tests/test_espejo.py`, `apps/onos/policy_mapper/policy_mapper.py`,
    `docs/R5_DESPLIEGUE.md`, `overlays/r1-ldap/ldif/custom/estructura.ldif`,
    `overlays/r2-policy/policy.yaml`, `overlays/r2-policy/policy_tables.py`,
    `overlays/r2-policy/tests/test_policy_tables.py`.
  - Archivo nuevo en ambas ramas (6): `apps/ids/integrador/exporter.py`,
    `apps/ids/tests/test_lab7_r5.py`, `docs/ESTADO_VNRT_ARCH_V2_L3_2026-12-07.md`,
    `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md`, `overlays/r2-policy/excepciones.py`,
    `overlays/r2-policy/tests/test_instalar_proactivo.py`.

**Conclusión para el viernes:** conviene integrar pasando por `integracion/r2-r5` (traer cada rama hacia
ella por separado) en vez de mezclar `redesign/arch-v2` y `topologia14-deploy` directamente — esa mezcla
directa sí requeriría resolver a mano los 16 archivos de arriba más decidir dónde quedan los movidos de
`R5/deploy/tests`. No se hizo ningún merge real, solo la simulación de lectura.

## Fix adicional (9/12/2026): la interfaz del agente 802.1X y el panel de Dani seguían oscuros

El fix de fondo claro pedido por Noha (8/12) solo tocó `portal_cautivo/server.py` (usa `data-bs-theme`).
`R1/agente_802_1x/agente.py` (interfaz web del agente en h1/h2) y `R2/panel/static/style.css` (panel de
Dani) usan un mecanismo CSS distinto, con un `@media(prefers-color-scheme:dark)` propio que seguía
sobreescribiendo a oscuro si el navegador/SO estaba en modo oscuro. Se quitó ese bloque en los dos
(commit `19e7199` de `topologia14-deploy`; el mismo fix también en la copia de
`tests/playground/agente_802_1x/` de este repo, commit `dec6de4`).

**Redesplegado en vivo (con el OK explícito de Gabriel en el chat):** `72_suplicante.yml` para h1-profesor
y h2-alumno (recopia `agente.py` y reinicia `r1-agente` sin tocar certificados activos ni la sesión
802.1X), y `panel_instalar.yml` para el panel en `server` (recopia `style.css` y reinicia `panel-red`,
respondió `200` en `/api/resumen`). Verificado visualmente en el navegador contra h2 forzando el navegador
a modo oscuro del sistema (`prefers-color-scheme: dark`): la página se mantuvo clara.

## Pendiente real de Sergio sin portar a `redesign/arch-v2` (9/12/2026)

Al revisar los 16 conflictos de contenido/add-add entre `redesign/arch-v2` y `topologia14-deploy`
(sección de arriba), el único que es un gap real (no solo reorganización de carpetas) es el fix de
**deny-wins** de Sergio en `policy_tables.py` (commit `4304930`, "R1/R2: bloqueo por intentos fallidos,
evaluar_acceso y deny-wins"):

- `servicios_permitidos()` en `topologia14-deploy` (`R2/policy/policy_tables.py`): si `policy.yaml` trae
  dos reglas contradictorias para el mismo (rol, servicio), **siempre gana la que deniega**
  (`res.get(r["dst"], True) and bool(r["allow"])`).
- `servicios_permitidos()` en `redesign/arch-v2` (`overlays/r2-policy/policy_tables.py`): **gana la
  última regla del archivo** — el bug original que Sergio arregló, todavía presente aquí.
- Confirmado que `servicios_permitidos()` se usa en el pipeline real de generación de flujos en ambas
  ramas (`policy_tables.py` y `excepciones.py`), no es código muerto: si alguien invierte dos líneas de
  `policy.yaml` en `redesign/arch-v2`, podría abrir un recurso sin que nadie lo note.
- También falta `evaluar_acceso()` (PERMIT/DENY con motivo) del mismo commit, pero esa función no tiene
  ningún caller real en ninguna rama (parece una utilidad para el Lab 7) — menor impacto.

**No se portó el fix todavía** — Gabriel avisó a Sergio directamente por WhatsApp, queda en sus manos
decidir cómo y cuándo portarlo.

**Fix aplicado:**
1. Se quitó la sección `portal:` de `policy.local.yaml` en ctrl-2 (quedó con solo `trusted`/`reenvio`, que sí
   son overrides legítimos de este despliegue). Backup dejado en
   `policy.local.yaml.bak-intento2`.
2. `sudo python3 infra/ctrl/backup_mapper_sessions.py && sudo docker compose up -d --force-recreate
   policy_mapper` (preserva sesiones Y fuerza la relectura del archivo).
3. `POST /policy/sync` para re-empujar a todos los switches.
4. Verificado: medición de pps antes/después sin tormenta (~1.2 pps máx); tabla 0 de `acc-1`/`acc-2` ya trae
   `IPV4_DST=10.0.0.60/32, TCP_DST=8080 → GOTO TABLA 60`; **`nc -zv 10.0.0.60 8080` desde `h2` (en cuarentena)
   ahora responde "succeeded"**.

**Pendiente:** falta probar el login real del portal (punto 1 de la lista de Dani) y el ascenso alumno→
profesor (punto 6) — la conectividad de red ya no es el bloqueo. Avisar a Dani que lo de tabla 60/vigilante
era una pista falsa, no hace falta que su equipo lo revise.

### Login real del portal confirmado (8/12/2026, mismo día): el portal habla HTTPS, no HTTP — el `curl` de prueba fallaba por eso, no por la red

Con la conectividad ya arreglada, `curl -s -i -d 'usuario=...&clave=...' http://10.0.0.60:8080/login` desde
`h2` (en cuarentena) seguía sin dar ninguna respuesta (`curl: (52) Empty reply from server`). Se revisó el
log en vivo del servicio (`ssh -p 5823 ...` al `server`, `journalctl -u r1-portal`) y se vio que el propio
mensaje de arranque dice **"Portal cautivo en `https://10.0.0.60:8080`"**: el portal sirve HTTPS, y un
`curl` sin TLS contra ese puerto se conecta a nivel TCP pero el servidor nunca llega a interpretar el
request (espera un ClientHello) y cierra sin responder — de ahí el "Empty reply", y por eso el log ni
registraba el intento.

**No era un bug de la red ni del portal.** Repitiendo con HTTPS:
```
curl -vk --max-time 5 -d 'usuario=guest01&clave=guest123' https://10.0.0.60:8080/login
```
el login funcionó de punta a punta: `HTTP/1.0 200 OK`, página "Conectado — Hola, guest01 · Rol: Invitado ·
método: Portal". El puerto SSH del `server` (`192.168.201.23`) es el **5823** por
`docs/Table_IP_Ports_VNRT.pdf` (`ssh -p 5823 ubuntu@10.20.11.14`), no documentado antes en este archivo.

**Queda pendiente:** el ascenso alumno→profesor (punto 6 de la lista de Dani) y avisar a Dani lo de la
pista falsa de tabla 60/vigilante.

### Ascenso alumno→profesor confirmado (8/12/2026, mismo día)

Con `h2` (`h2-alumno`, MAC `fa:16:3e:71:08:66`) ya autenticado por 802.1X como `alumno01` (vía el agente
local del host: `POST http://127.0.0.1:8080/api/conectar {"usuario":"alumno01"}`, rol Alumno, VLAN 20), se
hizo login en el portal real (`https://10.0.0.60:8080/login`) con la cuenta de persona `profesor01` /
`password123` desde el mismo equipo. Resultado: `200 OK`, página "Conectado — Hola, profesor01 · Rol:
Docente · método: Portal", y en el mapper (`GET /sessions`) la sesión de esa MAC quedó con
`"rol":"Docente", "vlan":10, "metodo":"Portal", "base":"alumno01@example.org"` — el ascenso real (el equipo
queda atado a su sesión 802.1X base, tal como describe `policy.yaml` → `ascenso: {alumno: [docente]}`).

**Trampa de quoting encontrada al automatizar el `POST /api/conectar` desde PowerShell:** pasar JSON con
comillas anidadas (`-d '{\"usuario\":\"alumno01\"}'` o con backtick `` `" ``) llega mal al remoto — PowerShell
y la re-codificación de argumentos para `ssh.exe` corrompen las comillas de un modo distinto según el
intento (a veces quedan barras invertidas literales en el JSON, a veces las comillas desaparecen del todo).
**Fix:** escribir el comando `curl` en un archivo de texto plano (con salto de línea LF, no CRLF: hay que
quitar el `\r` con `sed -i 's/\r$//'` si se edita en Windows) y mandarlo por stdin con
`Get-Content -Raw archivo.sh | ssh ... "bash -s"` — igual que ya se hacía para los scripts de Python de este
runbook. **Importante: usar `-Raw`**, no el `Get-Content archivo | ssh ...` normal: sin `-Raw`, PowerShell
tuberea el archivo línea por línea y reinserta CRLF en cada línea aunque el archivo en disco ya esté en LF,
y bash falla con `$'...\r': command not found` en cada línea.

**Limpieza tras la prueba:** se desconectó el 802.1X de `h2` por el agente (`POST /api/desconectar`), que
según su propio diseño avisa primero al mapper y borra TAMBIÉN la sesión del ascenso (no solo la base) —
confirmado: `/api/estado` en h2 quedó `"estado":"desconectado","sesion":null"` y `GET /sessions` del mapper
ya no trae esa MAC (solo queda la sesión, no relacionada, de `superadmin01` en el namespace `sa`). Medidor
de pps después: ~1.0 pps máx, sin tormenta.

**Queda pendiente:** avisar a Dani lo de la pista falsa de tabla 60/vigilante (único punto que falta de su
lista para este hilo).

### Demo con interfaz real y reglas de switch, a pedido de Dani (8/12/2026, mismo día)

Dani pidió exponer el portal "con interfaz y reglas de switch, como hice en el lab 7" (usando su panel,
pestaña Flujos, para sacar el código). Se hizo con túneles SSH + el navegador integrado:

1. **Interfaz del agente 802.1X** (`ssh -L 8081:127.0.0.1:8080 -p 5822 ubuntu@10.20.11.14`, luego
   `http://localhost:8081`): clic en "Conectar" con `alumno01` → pantalla "Autenticado — Acceso concedido
   como Alumno (VLAN 20)".
2. **Portal cautivo real** (mismo túnel SSH, `-L 8443:10.0.0.60:8080 -p 5822 ubuntu@10.20.11.14`, luego
   `https://localhost:8443`, aceptando el certificado autofirmado): la página ya reconoce el equipo
   autenticado y ofrece "Subir de rol"; con `profesor01`/`password123` → "Conectado — Hola, profesor01 ·
   Rol: Docente · método: Portal". Login real por navegador, no solo `curl`.
3. **Reglas de switch vía el panel de Dani** (`ssh -L 8480:127.0.0.1:8480 -p 5823 ubuntu@10.20.11.14`, luego
   `http://localhost:8480`): pestaña Flujos, switch `acc-2`, confirma la regla de sesión (prio 40001,
   `eth_src=fa:16:3e:71:08:66` → VLAN 10 → tabla 10) y la de rol Docente (prio 30000, `vlan=10,
   ip_dst=10.0.0.60/32, tcp_dst=8080` → tabla 60).
4. **`GET /api/politica/comparar?switch=acc-2`** (el backend del botón "Comparar", llamado directo con
   `curl` **desde el namespace `sa` de h2** — `sudo ip netns exec sa curl ...` — porque `10.0.0.50:8480` con
   privilegios de superadmin solo se alcanza desde ahí, no desde el túnel de solo lectura/emergencia):
   `esperados=53, instalados=66, coinciden=51, faltan=2, sobran=15`. Los 2 "faltan" y los 15 "sobran" son
   exactamente la trampa ya conocida (§8 del procedimiento): sin `codigo_politica` configurado, el panel
   interpreta lo esperado con el `policy_tables` del clon `topologia14` (otro formato), así que marca como
   "sobran" reglas reales del portal cautivo bien instaladas, y "faltan" reglas de rol que si acaso aplican a
   la VLAN de cuarentena (99), no a una sesión activa. **No es un bug nuevo ni algo que revisar.**

Túneles abiertos en pestañas de terminal aparte (no bloquean el resto del trabajo); cerrados al terminar.
h2 quedó limpio otra vez (mismo procedimiento de desconexión de arriba).

## Addendum 1 (versión v1, reemplazada — se deja solo como referencia histórica)

<details>
<summary>Diseño original de superadmin/panel/permisos_usuario (reemplazado por el addendum 2; no desplegado en vivo)</summary>

- `overlays/r2-policy/policy.yaml`: `roles.superadmin = {matriz: administrator, tabla: 45}` (matriz reusada,
  no propia). `portal.grupos.superadmin = superadmin`, agregado a `portal.login_directo`: entraba directo por
  el portal con usuario y clave de persona.
- Permisos puntuales: sección `permisos_usuario: {usuario_ldap: {servicio: true|false}}` en `policy.yaml`/
  `policy.local.yaml`; `policy_tables.permisos_usuario()` + `flujos_permiso_usuario()`; prioridad
  `PRIO_PERMISO_USUARIO = 30500`. `ActiveSession.override_flow_ids`.
- Panel: `POST /panel/login` (LDAP + token propio, igual patrón que ahora), `GET /panel/permisos`,
  `POST/DELETE /panel/permisos/{usuario}[/{servicio}]`, `GET /panel/devices`, `GET /panel/flows/{dpid}`.
  `apps/onos/policy_mapper/panel_static/index.html` (SPA sin build).
- Tests: `apps/onos/policy_mapper/tests/test_permisos_usuario.py` (borrado en el addendum 2) y los de
  `permisos_usuario`/`flujos_permiso_usuario` en `test_policy_tables.py` (reemplazados por los de
  `excepciones.yaml`).

</details>
