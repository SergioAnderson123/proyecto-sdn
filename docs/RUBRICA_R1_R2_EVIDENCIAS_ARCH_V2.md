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
| Bloqueo de acceso inválido | `apps/onos/policy_mapper/intentos.py` y `tests/test_portal_intentos.py`: 5 fallos por cuenta en 5 min disparan 15 min de bloqueo; el sexto intento devuelve 429. | Implementado y probado en unit tests; repetir en VNRT para evidencia actual. |
| Latencia promedio de autenticación | Historial de otras ejecuciones registra mediciones EAP-TLS; la bitácora actual confirma reautenticación EAP de h1/h2, pero no adjunta muestras ni promedio del despliegue de hoy. | Falta capturar muestras actuales y reportar promedio/mediana. |
| Roles y niveles | Política incluye docente, alumno, soporte, invitado y superadmin. El estado VNRT confirma pruebas actuales de docente y alumno; falta validar el equipo superadmin en vivo. | Cinco roles definidos; validación parcial. |
| Logins por segundo | Hay mediciones históricas de otro stack/topología en `docs/pendientes-entrega-1.md`; no son comparables al único ctrl-2 de arch-v2. | Falta benchmark actual con varios hosts/sesiones. |
| Flujo, API y políticas | `/webhook`, `/sessions`, `/sessions/logout`, `/portal/login`, `/events` y `/policy/sync`; 802.1X EAP-TLS y portal; documentación de prueba `docs/VALIDAR_H1_VNRT.md` y `docs/VALIDAR_PORTAL_DHCP_VNRT.md`. | Implementación presente; falta consolidar resultados del despliegue actual. |
| Registro seguro de fallos | Los rechazos se anotan en `/events` sin guardar contraseñas; los tests verifican los eventos y las respuestas 401/429. | Implementado en código; hacer prueba en vivo y guardar extracto saneado. |
| Pruebas unitarias y funcionales | Pruebas de `apps/onos/policy_mapper/tests`; pruebas funcionales VNRT de EAP documentadas. | Unitarias presentes; la ejecución no se pudo realizar en este entorno por falta de `pytest`. |

## R2: restringir recursos privilegiados

| Criterio | Evidencia encontrada | Estado |
|---|---|---|
| Nodos de red | Topología VNRT documenta cinco switches y dos hosts. | Verificado en la bitácora del 7-dic; refrescar inventario desde ONOS para evidencia de exposición. |
| Recursos críticos | Catálogo versionado en `overlays/r2-policy/policy.yaml`: biblioteca, plataforma de aprendizaje, portal, notas, registros, investigación, impresión, gestión de red y panel admin. | Nueve servicios catalogados; debe cotejarse qué endpoints responden ahora. |
| Sesiones activas | La nota de estado anterior registra sesiones de h1/h2 y superadmin, pero valores pueden cambiar después de reinicios. | Falta conteo actual y captura temporal. |
| Tasa de sesiones nuevas | No se halló benchmark de tasa en la topología `arch-v2`. | Falta medir y reportar. |
| Denegación por rol | Evidencia documentada: h2 alumno accede a `10.0.0.40:8001`, no a `10.0.0.50:8101`; h1 docente accede a servicios permitidos y recibe timeout en `10.0.0.50:8102`. | Validado en la bitácora; repetir como prueba formal y guardar resultados. |
| Recursos críticos protegidos | Matriz ACL por rol en `policy.yaml`, panel admin separado para superadmin y flujos de permiso/descarta generados por `policy_tables.py`. | Implementado; falta prueba en vivo de todos los roles, especialmente superadmin/panel. |
| Integración con R1 | El mapper liga sesión autenticada a MAC, puerto, VLAN/tabla de rol; ONOS instala el flujo 40001 que dirige a tabla de rol. | Diseño integrado; recapturar sesión y flujo desde ctrl-2. |
| Trazabilidad de accesos | El mapper registra admisiones, rechazos y cierres en `/events`; la política de red descarta tráfico no permitido. | La bitácora del flujo R2 no se registra por defecto como evento de aplicación. Falta decidir e implementar telemetría de intentos a recursos si el criterio exige usuario/servicio, además del log de decisión OpenFlow. |

## Defecto corregido en esta copia de trabajo

Con reenvío por tabla 60, la versión de `flujos_cuarentena` de la rama generaba reglas para tabla 99 que volvían a tabla 60. OpenFlow solo admite `goto_table` a una tabla con número mayor, por lo que esas reglas no se instalan correctamente. Se adaptó la corrección: en switches con reenvío proactivo, tabla 99 solo tiene DROP por defecto; las excepciones de ARP y portal siguen resolviéndose desde tabla 0. Se añadieron dos pruebas unitarias para `reenvio: proactivo` y la lista de switches del VNRT.

### Comprobación adicional en VNRT (ctrl-2)

- ONOS registra `BAD_TABLE_ID` para los intentos de instalar las salidas de tabla 99 hacia 60, también en el switch borde.
- En `sw-acc-1`, la consulta directa de OVS mostró la regla de tabla 0/prioridad 1000 hacia tabla 99 y el DROP por defecto de tabla 99 instalados; ambos tenían contadores de paquetes. Esto confirma que el aislamiento básico funcionaba aunque ONOS etiquetara la entrada como `PENDING_ADD`.
- En la consulta de ONOS aparecían siete reglas `PENDING_ADD` de tabla 99, incluidas las seis salidas inválidas y un DROP en el borde. No se borraron reglas ni se reinició el mapper; había tres sesiones activas. La salida de `ovs-ofctl dump-table-features` confirmó que el acceso admite tablas 1–253.

La modificación aún no se ha desplegado en ctrl-2. Reiniciar su mapper puede borrar sesiones activas. En este entorno no está disponible `pytest`, por lo que las pruebas añadidas quedan pendientes de ejecución en un entorno con dependencias del proyecto.

## Pendientes para dejar criterios R1/R2 respaldados por evidencia

1. Ejecutar la suite unitaria del mapper y de R2 en entorno con dependencias; guardar el resumen de resultados.
2. Tomar fotografía actual de ONOS: switches, sesiones, flujo 40001 y tablas de roles/ACL en cada acceso.
3. Ejecutar desde hosts de prueba la matriz de permitido/denegado para docente, alumno y superadmin, incluyendo el panel.
4. Ejecutar intento de login inválido controlado y guardar códigos HTTP y eventos sin credenciales.
5. Medir varias autenticaciones EAP-TLS, calcular promedio y dispersión; medir tasa de nuevas sesiones con carga gradual y baja.
6. Medir escalabilidad R2 reportando switches, servicios críticos y sesiones concurrentes; no extrapolar datos históricos de otra topología.
7. Añadir o acordar una fuente de logs para intentos de acceso a servicios protegidos. Los contadores de flujos prueban permiso/denegación, pero no identifican siempre el usuario que intentó cada conexión.
8. Desplegar la corrección de cuarentena solo con respaldo de sesiones y verificación posterior; sincronizar tabla 99 en ONOS y confirmar que no queden reglas pendientes.
