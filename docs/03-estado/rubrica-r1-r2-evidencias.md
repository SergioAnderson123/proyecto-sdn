# Matriz de evidencia de la rúbrica: R1 y R2

Estado elaborado a partir de `docs/ESTADO_VNRT_ARCH_V2_L3_2026-12-07.md`, la rúbrica TEL354 Ex2 y el código de `redesign/arch-v2`. R5 queda fuera de este alcance.

## Diseño de la topología evaluada

- Un único controlador: `ctrl-2` (`192.168.201.2`), sin clúster ONOS ni uso de `ctrl-3`.
- Cinco switches: dos core, borde y dos switches de acceso; dos hosts de prueba, h1 docente y h2 alumno.
- ONOS mantiene las sesiones 802.1X y los flujos; el Policy Mapper toma decisiones R1 y genera las políticas R2. El vigilante de capa 3 encamina por tabla 60.
- Los servicios críticos se catalogan en `overlays/r2-policy/policy.yaml`; la política local del VNRT define confianza y reenvío en `policy.local.yaml` (no versionado).

## R1: controlar acceso por rol

| Criterio | Evidencia encontrada | Estado |
|---|---|---|
| Bloqueo de acceso inválido | `apps/onos/policy_mapper/intentos.py` y `tests/test_portal_intentos.py`: 5 fallos por cuenta en 5 min disparan 15 min de bloqueo; el sexto intento devuelve 429. | 12 pruebas unitarias pasaron, incluido vencimiento del bloqueo y eventos sin clave. En VNRT solo se hizo un rechazo 401; no se provocó bloqueo de una cuenta real. |
| Latencia promedio de autenticación | Tres reautenticaciones EAP-TLS de h1 en arch-v2: 220.2 ms, 115.6 ms y 169.1 ms. Mediana: 169.1 ms; máximo: 220.2 ms. | Medida en vivo; h1 y sus flujos terminaron autorizados. Falta medir tasa de sesiones nuevas. |
| Roles y niveles | Tres sesiones activas corresponden a docente, alumno y superadmin; la matriz R2 en vivo confirmó sus permisos por rol. Soporte e invitado no se probaron en hosts separados. | Tres roles validados en vivo; dos definidos pero pendientes de prueba. |
| Logins por segundo | No hay benchmark actual de arch-v2. | Falta medir con carga gradual y varios intentos controlados. |
| Flujo, API y políticas | `/webhook`, `/sessions`, `/sessions/logout`, `/portal/login`, `/events` y `/policy/sync`; 802.1X EAP-TLS. El portal cautivo ahora responde desde h1/h2. | Parcialmente validado; faltan pruebas de login/logout del portal y consolidar evidencias. |
| Registro seguro de fallos | Un intento con identidad ficticia devolvió 401 en VNRT y `/events` registró el rechazo sin almacenar la clave. Las pruebas locales validan cinco 401, el 429 posterior y el evento de bloqueo sin guardar la contraseña. | 401 probado en vivo; secuencia 401/429 y bloqueo temporal probada en aislamiento con 12 pruebas. Las tres sesiones VNRT siguieron intactas. |
| Pruebas unitarias y funcionales | Suite local de `apps/onos/policy_mapper/tests` y `overlays/r2-policy/tests`. | 397 pruebas pasaron; 5 avisos deprecación, sin fallos. |

## R2: restringir recursos privilegiados

| Criterio | Evidencia encontrada | Estado |
|---|---|---|
| Nodos de red | ONOS en ctrl-2 reporta cinco switches y los dos switches de acceso del VNRT. | Verificado en vivo; falta adjuntar captura exportable a la entrega. |
| Recursos críticos | Catálogo versionado en `overlays/r2-policy/policy.yaml`; los nueve endpoints escuchan en el servidor y la matriz de rol se probó desde hosts reales. | Matriz docente/alumno/superadmin validada en vivo. |
| Sesiones activas | Mapper reportó tres sesiones; los tres flujos 40001 estaban `ADDED`. Tras recargar el mapper se restauraron las tres. | Verificado y conservado durante el ajuste del portal. |
| Tasa de sesiones nuevas | No se halló benchmark de tasa en la topología `arch-v2`. | Falta medir y reportar. |
| Denegación por rol | Se probó la matriz de nueve servicios desde docente, alumno y superadmin: 9/9 decisiones esperadas por rol. La tabla de resultados está incluida en esta nota. | Validado en vivo; falta adjuntar export/captura de ONOS. |
| Recursos críticos protegidos | La matriz ACL está en `policy.yaml`; el panel `10.0.0.50:8480` solo lo alcanza superadmin. | Validado en vivo para los tres roles; falta prueba de operaciones autenticadas del panel. |
| Integración con R1 | Las tres sesiones se ligan a MAC, DPID, puerto y VLAN; los flujos 40001 en tabla 0 estaban `ADDED`. | Verificado en ctrl-2 y tras reinicio del mapper. |
| Trazabilidad de accesos | El mapper registra admisiones, rechazos y cierres en `/events`; la política de red descarta tráfico no permitido. | La bitácora del flujo R2 no se registra por defecto como evento de aplicación. Falta decidir e implementar telemetría de intentos a recursos si el criterio exige usuario/servicio, además del log de decisión OpenFlow. |

## Defecto corregido en esta copia de trabajo

Con reenvío por tabla 60, la versión de `flujos_cuarentena` de la rama generaba reglas para tabla 99 que volvían a tabla 60. OpenFlow solo admite `goto_table` a una tabla con número mayor, por lo que esas reglas no se instalan correctamente. Se adaptó la corrección: en switches con reenvío proactivo, tabla 99 solo tiene DROP por defecto; las excepciones de ARP y portal siguen resolviéndose desde tabla 0. Se añadieron dos pruebas unitarias para `reenvio: proactivo` y la lista de switches del VNRT.

### Comprobación adicional en VNRT (ctrl-2)

- ONOS registra `BAD_TABLE_ID` para los intentos de instalar las salidas de tabla 99 hacia 60, también en el switch borde.
- En `sw-acc-1`, la consulta directa de OVS mostró la regla de tabla 0/prioridad 1000 hacia tabla 99 y el DROP por defecto de tabla 99 instalados; ambos tenían contadores de paquetes. Esto confirma que el aislamiento básico funcionaba aunque ONOS etiquetara la entrada como `PENDING_ADD`.
- En la consulta de ONOS aparecían siete reglas `PENDING_ADD` de tabla 99, incluidas las seis salidas inválidas y un DROP en el borde. No se borraron reglas ni se reinició el mapper; había tres sesiones activas. La salida de `ovs-ofctl dump-table-features` confirmó que el acceso admite tablas 1–253.

La corrección de cuarentena y la política de reenvío proactivo están desplegadas en ctrl-2. El mapper ahora guarda sesiones en `/var/lib/sdn-policy-mapper/sessions.json`; al reiniciar valida los flujos 40001 antes de restaurarlas y no borra flujos durante esa recuperación. La suite local de R1/R2 pasó con 397 pruebas y 5 avisos deprecación.

## Validación adicional en vivo: portal VNRT (7-dic-2026)

- Se encontró una discrepancia de despliegue: `r1-portal` estaba activo en `server`, pero escuchaba en `10.0.0.10:8443`; el mapper apuntaba al gateway antiguo `192.168.201.254:5000` y R2 permitía el portal en `10.0.0.60:8080` con un DPID de laboratorio.
- Se corrigió únicamente el `MAPPER_URL` de `r1-portal` a `http://192.168.201.2:5000`. El servicio volvió a `active` y respondió HTTPS 200.
- Se respaldó `policy.local.yaml` en ctrl-2 y se añadió la ubicación real del portal (`10.0.0.10:8443`, MAC del servidor y ambos switches de acceso); se reinició solo `policy_mapper` y se ejecutó `/policy/sync`.
- Antes del reinicio, las tres sesiones tenían flujo 40001 `ADDED`; después, el mapper informó las tres sesiones restauradas. Ninguna sesión cambió de rol.
- El portal devolvió HTTP 200 desde h1 (`Sesión activa`) y h2 (`Equipo conectado`, opción `Subir de rol`). Los contadores físicos de OpenFlow aumentaron en las tablas 10 y 20.
- Se fijó en h1/h2 el certificado público del servidor. Desde ambos, `curl --cacert ...` devolvió HTTP 200 con `tls_verify=0`; la huella coincide con el certificado presentado y el SAN cubre `10.0.0.10`.
- Se respaldaron 15 reglas obsoletas que todavía autorizaban `10.0.0.60:8080` en el borde y los dos accesos, y luego se retiraron solo esas reglas. La copia protegida quedó en `/home/ubuntu/portal-stale-flows-20261208-022622.json`. La consulta posterior no encontró ninguna regla vieja; las nuevas aparecen `ADDED` y h1/h2 volvieron a obtener HTTPS 200 con TLS válido.
- La vista actual de ONOS reporta 169 flujos `org.campus.r2`, todos `ADDED`, sin `PENDING_ADD` ni `PENDING_REMOVE`.
- Una prueba única con el usuario ficticio `rubrica-probe-20261207-0229` respondió 401; `/events` guardó `tipo=rechazado` y `detalle=Portal: usuario o contraseña incorrectos`, sin la clave ficticia. El mapper mantuvo las tres sesiones.
- La suite aislada `test_portal_intentos.py` pasó sus 12 pruebas: cinco claves incorrectas responden 401, el siguiente intento responde 429, el bloqueo expira según el reloj simulado y `/events` no conserva claves. LDAP y el reloj son simulados; esto no constituye una prueba de bloqueo en el VNRT.
- Tres reautenticaciones medidas por transición de estado EAP en h1: 220.2 ms, 115.6 ms y 169.1 ms; mediana 169.1 ms, máximo 220.2 ms. El resumen automático falló al serializar, pero las tres muestras se imprimieron y el medidor verificó EAP SUCCESS al final; luego ONOS confirmó el flujo de h1 `ADDED` y el mapper conservó las tres sesiones.
- No se usaron credenciales reales ni se cambiaron sesiones durante estas comprobaciones. El login de invitado y el ascenso de alumno a docente quedan pendientes.

## Matriz de acceso R2 desde los hosts del VNRT (8-dic-2026)

Prueba TCP unicast con conexión breve a los nueve servicios críticos; no envía broadcast ni modifica reglas o sesiones.

| Origen/perfil | Permitidos y alcanzables | Denegados y bloqueados | Resultado |
|---|---|---|---|
| h1 / docente | `10.0.0.40:8001,8002,8003`; `10.0.0.50:8101,8103,8104` | `10.0.0.50:8102,8105,8480` | 9/9 esperado |
| h2 / alumno | `10.0.0.40:8001,8002,8003` | `10.0.0.50:8101,8102,8103,8104,8105,8480` | 9/9 esperado |
| namespace `sa` / superadmin en h2 | Los nueve servicios: `10.0.0.40:8001,8002,8003`; `10.0.0.50:8101,8102,8103,8104,8105,8480` | Ninguno | 9/9 esperado |

La prueba confirma alcance de red TCP según la ACL; no comprueba las operaciones ni el login propio de cada aplicación.

## Estado de MAB/fallback en la arquitectura actual (9-dic-2026)

- El mapper contiene `POST /api/mab-request`: las MAC registradas se resuelven por LDAP; las no registradas se delegan a `r2-mab-vm:5001`. El contenedor R2 MAB quedó saludable y se confirmó la conectividad interna desde `policy_mapper`.
- ONOS ejecuta la app `pe.edu.sdn.fallback-mab` v1.1.2 como nodo único `10.50.0.2`. Instala reglas ARP de prioridad 40004 solo en `acc-1/1` y `acc-2/1`, con medidor DROP de 10 pps/ráfaga 10 y continuación a tabla 60; el flujo global R2 40002 y el proxy ARP de tabla 60 permanecen.
- Se identificó y corrigió que el hostname Docker `policy_mapper` con guion bajo causaba `IllegalArgumentException` al construir la petición HTTP Java. La app ahora usa `http://10.50.0.1:5000/api/mab-request`, comprobado desde el contenedor ONOS con HTTP 200.
- Se probó en vivo una hija temporal `02:7a:14:00:00:23` generando un solo ARP desde un macvlan de h1. El servicio creó una sesión hija asociada al padre docente de `acc-1/1`, VLAN 10, con flujo temporal `50384023002766843`. En la verificación posterior, el servicio devolvió `sessions: []` y ONOS no listó un flujo para esa MAC, consistente con la expiración TTL de 60 s y la limpieza de sesión.
- Se probó en vivo la cuota: las MAC `02:7a:14:00:00:31` y `02:7a:14:00:00:32` quedaron `ACTIVE` bajo la misma sesión docente; la tercera MAC `02:7a:14:00:00:33` recibió HTTP 403. Los registros del backend muestran dos respuestas HTTP 200 y una 403.
- La revocación en vivo se intentó con las MAC `...:51` y `...:52`: ambas se observaron `ACTIVE`; se ejecutó `logoff` del padre y luego `logon`, y h1 volvió a `AUTHENTICATED`/`Authorized` con `EAP SUCCESS`. `/sessions` apareció vacío en una consulta y luego volvió a mostrar las dos hijas; la siguiente consulta volvió a estar vacía. Como las reglas tienen TTL de 60 s y no se capturó el momento exacto de borrado ni un registro explícito de revocación, no se puede distinguir si el vaciado fue por revocación o expiración. Resultado en vivo: inconcluso.
- La primera prueba falló de forma segura porque h1 conservaba autorización AAA antigua pero no tenía sesión en el mapper. Se reautenticó EAP-TLS, se confirmó `EAP SUCCESS` y la sesión de h1 reapareció antes de la admisión MAB satisfactoria. El host padre quedó autenticado; la macvlan temporal se eliminó.
- La app es de instancia única para ctrl-2 y no ofrece failover MAB ante caída de ONOS/ctrl-2. No se probó failover del controlador.
- El OAR se compiló y sus 2 pruebas Java pasaron; las 27 pruebas del backend ya pasan localmente. **MAB/fallback, cuota de dos hijas y rechazo de la tercera están verificados en vivo. La revocación pasó en pruebas locales, pero en vivo quedó inconclusa por el TTL de 60 s; h1 quedó reautenticado. Faltan capturas/exportables y failover MAB.**

## Pendientes para dejar criterios R1/R2 respaldados por evidencia

1. Completado: 397 pruebas del mapper y R2 pasaron (5 avisos deprecación).
2. Matriz de nueve servicios por docente, alumno y superadmin registrada arriba; falta adjuntar export/captura de ONOS (switches, sesiones y flujos).
3. Probar panel autenticado y las operaciones de portal que cambian estado (login invitado y ascenso/logout), con reversión comprobada.
4. Parcialmente completado: 401 comprobado en vivo y la secuencia 401/429, expiración y auditoría segura pasó en 12 pruebas aisladas. No se bloqueó una cuenta real en el VNRT.
5. EAP-TLS completado (mediana 169.1 ms); falta medir tasa de sesiones nuevas en arch-v2. Los datos de otras topologías no cuentan.
6. Medir escalabilidad con distintos números de switches, servicios y sesiones concurrentes.
7. Completado (código): el mapper registra en `/events` un evento `acceso_servicios` por cada admisión 802.1X, con qué servicios críticos puede y no puede alcanzar esa identidad según su rol (complementa, no reemplaza, los contadores OpenFlow). Falta la captura/export en vivo del VNRT.
8. Completado: reglas antiguas del portal respaldadas y retiradas; las reglas correctas están `ADDED` y aparecen en las tablas físicas de los dos accesos.
9. MAB/fallback: admisión canaria, cuota de dos hijas y rechazo de la tercera verificados en vivo en ctrl-2. Revocación en vivo inconclusa por TTL de 60 s; pruebas unitarias de revocación aprobadas y h1 reautenticado. Falta adjuntar capturas/exportables y documentar la ausencia de failover MAB.
