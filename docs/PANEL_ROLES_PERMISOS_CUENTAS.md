# Panel: permisos por usuario, roles, cuentas y equipos con certificado (9-dic-2026)

> **En `redesign/arch-v2`:** el código del panel vive en la rama `topologia14-deploy` (`R2/panel`, playbook `panel_instalar.yml`); aquí están el mapper (`apps/onos/policy_mapper`) y la política (`overlays/r2-policy`). Para levantar la red manda `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md`.

Guía de lo que el panel de la red permite **cambiar** desde el 9-dic, cómo está hecho, cómo se instala y cómo se comprueba. Antes el panel era solo de lectura (`PANEL_ADMIN.md`). Lo que sigue se probó en el VNRT, salvo lo que figura en «Qué no se probó».

## 1. Qué se puede hacer

| Pestaña | Acción | Dónde queda guardado |
|---|---|---|
| **Permisos por usuario** | Dar a una cuenta de docente un servicio que su rol no tiene (hasta 3 servicios, motivo obligatorio, fecha de vencimiento opcional) y quitarlo | `excepciones.yaml` |
| **Roles y cuentas** | Cambiar los servicios que alcanzan `docente`, `alumno`, `invitado` y `soporte`, y restaurarlos | sección `ajustes` de `roles.yaml` |
| | Crear, cambiar y borrar **roles propios** (nombre, servicios y cómo se entra) | sección `roles` de `roles.yaml` |
| | Crear y borrar **cuentas del portal** para `docente`, `invitado` y los roles propios | LDAP |
| | Asignar un **equipo con certificado** (h1, h2) a un rol propio, o devolverlo a `alumno` | grupo LDAP del equipo |
| **Políticas** | Ver roles, matriz y reglas esperadas **en vivo** (incluye lo creado desde el panel) | — |
| **Políticas → Comparar con un switch** | Esperado frente a instalado, sin foto | — |

Todo se aplica al instante: se rehacen las tablas de los switches y se actualizan las sesiones abiertas.

## 2. Quién puede cambiar algo

| Entrada | Puede |
|---|---|
| Túnel de solo lectura (`localhost:8480`, conexión local al server) | **Solo leer.** Las pestañas de edición lo avisan |
| Puente del superadmin (`localhost:8490`, sale desde el namespace `sa` de h2) | Leer y, **iniciando sesión con la clave de `superadmin01`**, cambiar |

Se exigen las dos cosas: venir del equipo superadmin (el panel lo reconoce por la IP y su sesión 802.1X) y la clave del grupo LDAP `superadmin`. El panel no valida nada por su cuenta: reenvía al Policy Mapper, que comprueba el token y aplica. El token vive solo en la memoria de la página: al recargar hay que volver a entrar.

La clave de `superadmin01` se cambia en LDAP con `ldappasswd` (la elige y la escribe quien administra; no está en el repositorio).

## 3. Cómo funciona

```
navegador ──HTTP──> panel (server, 10.0.0.50:8480) ──HTTP──> Policy Mapper (ctrl-2, :5000) ──> LDAP, ONOS
   (puente de h2)        /api/admin/*                          /panel/*   /policy/*
```

- **Panel** (`R2/panel`): `permisos.py` valida la forma de cada petición y la reenvía con el token; `panel.py` solo atiende `/api/admin/*` a la conexión del superadmin. Todo lo demás sigue siendo de solo lectura (405).
- **Mapper** (`apps/onos/policy_mapper`): `roles_propios.py` aplica los roles y ajustes sobre `policy.yaml` al cargar la política; `ldap_admin.py` hace los cambios en LDAP.
- **Archivos del mapper**, en el volumen `/var/lib/sdn-policy-mapper` (variables `EXCEPCIONES_PATH` y `ROLES_PATH` en `infra/ctrl/compose.yml`). `policy.yaml` no se toca; borrar `roles.yaml` devuelve todo a como estaba. `/r2_policy` se monta de solo lectura.

### Rutas del mapper

| Ruta | Para qué |
|---|---|
| `POST /panel/login`, `/panel/logout` | Sesión del panel (LDAP, grupo `superadmin`) |
| `GET/POST/DELETE /panel/excepciones[/usuario]` | Permisos por usuario. El GET trae también las cuentas elegibles (grupo `profesor`) y lo que cada rol ya tiene |
| `GET /panel/roles` | Roles propios, roles ajustables, servicios elegibles, cuentas y equipos |
| `POST/DELETE /panel/roles/{nombre}` | Crear, cambiar o borrar un rol propio |
| `POST/DELETE /panel/roles-base/{rol}` | Ajustar o restaurar un rol de `policy.yaml` |
| `POST/DELETE /panel/cuentas[/usuario]` | Cuentas del portal |
| `POST /panel/equipos/{usuario}` | Pasar un equipo con certificado a un rol |
| `GET /policy/efectiva`, `/policy/esperados/{dpid}`, `/policy/por-rol`, `/policy/propios` | Lectura, sin token, para Políticas y Comparar |

## 4. Reglas de protección

- `admin_panel` y `network_management` **no se pueden dar** a ningún rol ni por excepción. El superadmin no se ajusta ni cambia de rol.
- Un permiso especial solo va para **cuentas de persona** del rol docente (nunca para la identidad de un equipo). Máximo 3 servicios por cuenta.
- Solo se borran las cuentas creadas desde el panel (marca `employeeType=panel` en LDAP). `profesor01`, `alumno01`, `guest01` y los equipos no se pueden borrar desde aquí.
- Un rol propio con cuentas o equipos asignados no se puede borrar. Al borrar una cuenta se cierra su sesión.
- Las claves de las cuentas se guardan con hash SSHA y no se escriben en la bitácora. Mínimo de 8 caracteres.
- Nombres de rol: 3 a 16 letras minúsculas o números; no pueden coincidir con un rol existente. La tabla (= VLAN) se toma entre 11 y 49, sin las ya usadas (20, 40, 45).

## 5. Roles propios y cómo se entra

Cada rol propio tiene sus servicios y, como mínimo, una forma de entrada:

| Entrada | Quién la usa | Cómo funciona |
|---|---|---|
| **Ascenso** | Una persona con cuenta del portal | Entra en el portal desde un equipo ya autenticado como alumno y lo sube de rol, igual que docente |
| **Cuenta directa** | Una persona con cuenta del portal | Entra desde un equipo sin sesión, como invitado |
| **Certificado** | Un equipo (h1, h2) | El certificado no cambia: se asigna la identidad del equipo al rol. En LDAP pasa al grupo `rol_<nombre>` |

**Los roles por certificado no necesitan cambiar RADIUS.** RADIUS solo nombra los grupos fijos; si no nombra ninguno, el mapper busca en LDAP el grupo `rol_<nombre>` del equipo y asigna ese rol. Esto se comprobó con `alumno02` (h2) y `alumno01` (h1): entraron por 802.1X con el rol nuevo.

Se asigna la **identidad del certificado**: `alumno01` está atada en LDAP a la MAC, switch y puerto de h1, y `alumno02` a los de h2. Cambiar el rol de un equipo cierra su sesión; hay que pulsar Conectar otra vez en la página de su agente. Usar el certificado de un equipo en otro está protegido (§8).

## 6. Qué reglas instala el mapper y cuándo

El **Policy Mapper** (contenedor `policy_mapper` de ctrl-2) instala las reglas de tabla por rol a través de ONOS, bajo la aplicación `org.campus.r2`. Son **permanentes** (sin plazo) y quedan aunque nadie use el rol:

| Regla | Cuándo existe |
|---|---|
| Tabla del rol: ARP, portal, un flujo por servicio y un descarte final | Siempre, mientras exista el rol |
| Sesión (tabla 0, prioridad 40001, puerto + MAC) | Mientras haya sesión |
| Permiso especial (prioridad 30500, con la MAC del equipo) | Solo mientras la cuenta tenga sesión |
| Tabla 60 (por dónde se reenvía) | La instala el vigilante, no el mapper |

El mapper revisa cada switch cada **15 s** y reinstala lo que falte; al guardar o borrar un rol borra la tabla de ese rol y la reinstala. **La sincronización solo añade**: nunca borra reglas que la política ya no pide (§8).

Un permiso especial se refleja en Políticas → «Reglas de excepción en los switches» (pestaña «Permisos por usuario»). Al cerrar la sesión docente se borra la regla de ese switch, y al entrar desde otro equipo se instala en el switch de ese equipo.

## 7. Instalar y comprobar

Cierra antes cualquier sesión docente: el respaldo del mapper se niega a reiniciar con un ascenso activo.

```bash
# Mapper (ctrl-2): reinicio forzado conservando las sesiones. `up -d` a secas NO reinicia si solo cambió código montado
ssh -t ubuntu@192.168.201.2 "cd /home/ubuntu/proyecto-sdn-redesign && git pull --ff-only && sudo python3 infra/ctrl/backup_mapper_sessions.py && cd infra/ctrl && sudo docker compose up -d --no-deps --force-recreate policy_mapper"
# Panel (server)
cd ~/proyecto-sdn && git pull && cd R1/deploy/topologia14 && PLAYBOOK=panel_instalar.yml ./lanzar.sh -e escuchar=0.0.0.0
# Puente del superadmin en h2 (déjalo abierto), y luego en el PC:  ssh -L 8490:127.0.0.1:8490 -p 5822 ubuntu@10.20.11.14
ssh -t ubuntu@192.168.201.22 "sudo python3 /tmp/proxy_superadmin.py"
```

El mapper nuevo corta la sesión del panel: recargar con `Ctrl+F5` y entrar otra vez.

| Prueba | Esperado |
|---|---|
| Desde el namespace del superadmin: `ip netns exec sa nc -zv -w 3 10.0.0.50 8480` | `succeeded`; desde h1 o h2 normales, `timed out` |
| Permiso `profesor01` → `student_records`, h1 como docente: `nc` a `10.0.0.50:8102` | `succeeded`; tras «Quitar», `timed out` |
| Regla de excepción en acc-1 con la MAC de h1; tras cerrar sesión desaparece | Tabla «Reglas de excepción» |
| Rol con `print_server`; equipo asignado: `nc` a `:8104` y `:8101` | `succeeded` y `timed out` |
| Ajustar `alumno` con `print_server` y probar desde h2; luego Restaurar | `succeeded`; tras restaurar, `timed out` |
| Políticas → Comparar en acc-1, acc-2 y borde | 0 faltan y 0 sobran |
| Tras asignar un rol propio, `GET /sessions` | El equipo con rol propio, VLAN de ese rol |

## 8. Trampas que aparecieron

- **El navegador conservaba la página anterior**: tras instalar el panel, `Ctrl+F5`. Se puede comprobar qué sirve el server con `curl -s http://127.0.0.1:8480/app.js | grep -c 'concat(d.roles.map'` (debe dar `1`).
- **La sincronización no borra**: al cambiar la sección `portal:` quedaron flujos del portal viejo (23, en los accesos y el borde) que el panel marcaba como «sobran». Se borraron por id desde la API de ONOS, tras guardar una copia (`PROCEDIMIENTO_...`, §8).
- **Usar el certificado de un equipo en otro.** Con el dueño conectado (`alumno01` en h2 mientras h1 tiene sesión) el mapper lo tomaba por un reintento y no dejaba rastro; ahora registra un evento «conflicto» sin bloquear a nadie y la página del intruso muestra «Acceso denegado». Con el dueño **sin sesión** (`alumno02` desde h1), el mapper **bloquea la MAC del equipo intruso: 600 s sin tráfico**; se levanta borrando el flujo de prioridad 45000 de esa MAC en ONOS. Para evitarlo, la página de cada equipo preselecciona su propia identidad; al reconectar equipos tras mover identidades, se conecta primero el que cede la suya.
- **Una sesión con su flujo perdido** (el mapper cree que existe y ONOS no): `backup_mapper_sessions.py` se niega a respaldar. Reautenticar no lo reinstala; hay que cerrar la sesión (`110_superadmin_equipo.yml -e accion=parar`) y abrirla de nuevo.
- **`wpa_supplicant` suelto** en un equipo: reautentica cada minuto y el mapper anula el ascenso cada vez que el equipo reautentica. Se detecta con `ps -o pid,cmd -C wpa_supplicant`: debe haber el del sistema y el del agente.
- **El puente del superadmin ya abierto**: «Address already in use» no es un fallo; se puede usar el que está activo.
- **Las reglas de la tabla de un rol nuevo salen un momento en `PENDING_ADD`**; pasan a `ADDED` en segundos. Si no, mirar la API de ONOS.

## 9. Qué no se probó

- **Cuenta del portal con un rol propio** (crearla y subir un equipo con ella): la lógica está probada con pruebas automáticas, pero no se llegó a usar en la red real.
- **Reinicio de ONOS y del server**: el server quedó preparado para arrancar sus servicios solo; no se comprobó con un reinicio.
- Roles propios por certificado dependen de que RADIUS acepte la autenticación aunque no nombre el rol: funcionó con tu RADIUS actual; si se reconstruye RADIUS con otra configuración, repetir la prueba.
- «Reglas que R2 instala» y «Comparar» usan el mapper en vivo; si el mapper no contesta recurren a la foto de `panel_config.yml`, que ya pide al mapper los roles propios y ajustes (`PANEL_MAPPER_URL`).
- Cuentas de otros roles fijos (alumno, soporte) no se crean desde el panel: son identidades de equipo, no de persona.

## 10. Archivos

`R2/panel/permisos.py` (reenvío y validación), `R2/panel/panel.py`, `R2/panel/static/{index.html,app.js,style.css}` · `overlays/r2-policy/{roles_propios.py,ldap_admin.py,excepciones.py,portal_auth.py,policy_tables.py}` · `apps/onos/policy_mapper/policy_mapper.py` · `infra/ctrl/compose.yml` · pruebas: `R2/panel/tests/test_permisos.py`, `apps/onos/policy_mapper/tests/test_roles_propios.py`, `test_excepciones_y_panel.py`.
