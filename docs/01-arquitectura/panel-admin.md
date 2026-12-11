# Diseño: panel web de administración (borrador original, 23-nov-2026)

> **Portado de `topologia14-deploy`, con rutas adaptadas a esta rama.** Dos diferencias de arquitectura a tener
> en cuenta leyendo lo de abajo:
> 1. **Alcance de la v1 superado.** Este documento describe el diseño original, de **solo lectura**. En esta
>    rama el panel (`apps/panel`) ya creció más allá de la v1 con funciones de **escritura** (roles propios,
>    cuentas del portal, excepciones por sesión, mover equipos de rol) — ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`,
>    que es la referencia vigente para operar. Este documento conserva el razonamiento y las decisiones
>    originales de diseño, varias de las cuales siguen aplicando (el modelo de acceso por rol/IP, la arquitectura
>    de agregador+caché).
> 2. **Era un diseño para un clúster ONOS de 3 nodos con HA** (réplicas del mapper, Atomix, etcd, detector de
>    "vistas desiguales" entre nodos, mastership por switch). **El VNRT de esta rama corre un solo nodo ONOS
>    (ctrl-2)**: no hay réplicas, Atomix ni divergencia de vistas que reparar. Las secciones sobre eso (7, parte
>    de 2 y 4) son diseño/contexto histórico, no un mecanismo activo en este VNRT. Las rutas: `R2/panel` →
>    `apps/panel`, `R2/policy` → `overlays/r2-policy`, `R5/deploy/prioridades.yaml` → `overlays/prioridades.yaml`;
>    `PANEL_ADMIN.md` (la guía operativa de la v1 original) no existe en esta rama — su rol lo cumple
>    `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.

**Estado (24-nov, histórico): las fases 1 y 2 están construidas, desplegadas y probadas en la red real de t14. Este documento conserva el diseño y las decisiones.** Código original en `R2/panel/` (`datos.py` lógica pura, `panel.py` recolector y servidor, `static/` la página; 214 pruebas). Lo que muestra: resumen con avisos, sesiones, eventos con filtros y las vistas de ONOS por nodo (el detector de vistas desiguales, en pantalla). Solo biblioteca estándar de Python; solo GET. **Acceso (decisión del equipo): solo el rol `superadmin` entra y edita, sin contraseña ni token** (sección 8): `datos.decidir_acceso` toma la IP de origen, la busca en ONOS (`/hosts`) y en las sesiones del mapper, y solo deja pasar si el rol de esa sesión es el de administración; el único camino alterno es el túnel SSH local, de **emergencia y solo lectura** (editar exige siempre el rol). Este mismo mecanismo (`decidir_acceso`, con el mismo nombre) sigue en `apps/panel/datos.py` de esta rama. **Pendiente (histórico, t14):** la reparación manual (fase 3). Lo escribe quien mantiene la capa 3 y el vigilante (R2) a partir de lo que se vio operando la slice el 23-nov; las decisiones abiertas están marcadas para que las revise el equipo.

**Fase 2 (vigilante), construida el 23-nov y desplegada el 24-nov (t14, 3 nodos):** el vigilante publica `GET /estado` (24 pruebas con los datos reales de la slice): switches con su nivel y su padre hacia la raíz, cada cable que alguna vez vio con su uso (`arbol` si algún árbol de destino lo usa, `reserva` si está vivo y sin uso, `caido`) y un historial de eventos (cable o switch caído o restaurado, cambio detectado con los flujos por switch, aplicado, alta rápida, red partida y recuperada). Solo registra: no cambia ninguna decisión, y un fallo al armarlo solo da un aviso en el log. No incluye hosts, MAC ni IP. El panel lo lee del vigilante que manda (1 petición más por ronda) y lo enseña en la pestaña **Vigilante**: topología en SVG (los cables rodean los switches que se les cruzarían) e historial; los cables caídos y la red partida suben a los avisos del resumen. **Con los datos reales, los 7 cables están «en uso»** (hay árboles hacia acc-1, acc-2 y el borde): ningún cable queda de reserva hoy. Las reglas de los switches con filtros se hicieron después (siguiente párrafo).

**Flujos de los switches con filtros y comandos de `ovs-ofctl` (24-nov, desplegado y probado en la red real de t14):** pestaña **Flujos** (`flujos.py`, 47 + 15 pruebas; en esta rama `apps/panel/flujos.py`). Lee los flujos de UN switch del nodo **maestro** (nunca de otro — en el VNRT de ctrl-2 único siempre es el único nodo), bajo demanda, con caché de 10 s (mínimo 3 s entre lecturas aunque se pulse «Releer»), una lectura a la vez en todo el panel y 16 s de espera; si ONOS falla enseña la lectura anterior marcada como antigua. Filtros: tabla, prioridad (valor o rango), quién la instaló, estado, puerto de entrada, MAC, EtherType, VLAN, IP origen/destino, protocolo, puertos TCP/UDP, acción (salida, ir a tabla, medidor, descarte, controlador, modifica), solo con paquetes y texto; orden y paginación. Cada regla trae su **explicación** (catálogo prioridad/tabla; una prueba vigila que no falte ninguna prioridad de `overlays/prioridades.yaml`). **Generador de comandos:** con los mismos filtros arma el `ovs-ofctl -O OpenFlow13 dump-flows br0 "..."` equivalente (la prioridad, las acciones y los paquetes van con `grep -E`, porque ovs-ofctl no los filtra; el rango de prioridad se convierte en una expresión como `priority=[4-9][0-9]{4}[, ]`, comprobada contra todos los números, y **cada comando trae la explicación de cada una de sus partes**, para poder defenderlo en una presentación), el `ofproto/trace` de un paquete concreto y notas sobre lo que ovs-ofctl no puede hacer (el estado es de ONOS; `ip_dst` exacto no muestra las rutas por prefijo que la contienen; para eso está «cubre» y la traza). El cookie de una app se deduce del id del flujo (`id >> 48`). Los valores de los filtros nunca pueden colar un comando (solo caracteres inofensivos). **Validado contra un Open vSwitch real** (contenedor Ubuntu 24.04): 35 comandos generados, todos válidos. Probado con ONOS real: la prueba A (conteos, contadores y cookie por app) coincide con el switch; la traza y la caída de enlace siguen en pruebas.

**Políticas de R2 y archivos fijos (24-nov, desplegado y probado en la red real de t14):** pestañas **Políticas** y **Configuración**. El panel sigue usando solo la biblioteca estándar: quien lee el YAML es `exportar_config.py` (en esta rama `apps/panel/exportar_config.py`), que corre en el borde (con PyYAML, por Ansible) y deja un JSON; `panel_config.yml` lo genera (recoge las copias del repo y de cada controlador, ejecuta el exportador y lo deja en `/etc/panel-red/config.json` del server; solo lee) y el panel lo relee solo cuando cambia. **No se actualiza solo:** hay que repetir `panel_config.yml` tras cambiar algo, y la pantalla dice de hace cuánto es la foto. *Configuración:* `policy.yaml`, `policy.local.yaml`, el plan de subredes, los **hosts estáticos**, la unidad del vigilante (sus argumentos) y el mapa de prioridades, con las copias de cada fuente (huella y tamaño), el estado (`igual`, **`diverge`**, `una_copia`, `sin_datos`) y el diff entre el repo y lo desplegado. *Políticas:* roles (grupo LDAP -> matriz -> tabla y VLAN), matriz rol/servicio con «sin regla» distinguido de «denegado», catálogo de servicios (y los que tienen reglas pero ningún host, como `internet`), portal, ascenso, cuarentena, confianza y los flujos que R2 instala en la tabla de cada rol, calculados con el MISMO código que el mapper (`policy_tables`; solo se hizo opcional su `import httpx`). **Comparar con un switch:** los flujos que la política espera frente a los instalados bajo el appId de R2 (faltan / sobran). Pendiente de esta parte (histórico, t14): la configuración JSON de las apps de ONOS (DHCP, gateway-arp, medidores) y el flujo de edición con simulación (§12), que sigue siendo solo diseño; en esta rama tampoco se construyó edición de esos JSON desde el panel.

**Corrección al leer el código del mapper (`eventos.py`), histórica de t14:** en modo HA la bitácora **sí se guarda en etcd** (`events`, máximo 200), no por réplica como decía la sección 2 original. **En esta rama no hay HA ni etcd**: `eventos.py` guarda en memoria del único proceso del mapper (se reinicia con él, igual que el gestor de sesiones).

## 1. Qué se quiere

Un servicio web para quien administra la red, con:

1. **Eventos y logs del Policy Mapper** y **usuarios en sesión**.
2. **Rutas del vigilante**: el árbol activo, los puertos bloqueados y cómo cambia al recalcular (dibujado, no solo texto).
3. **El detector de vistas desiguales** y lo que le convenga ver a un administrador: salud de ONOS, Atomix, mapper, vigilante, DHCP, medidores. *(En el VNRT de ctrl-2 único de esta rama no hay vistas que divergir entre nodos: esta pieza queda sin objeto aquí.)*
4. **Reglas de los switches con filtros.**
5. **Reparación manual** de una vista de ONOS que quedó desigual (la reparación automática queda fuera por ahora, a propósito). *(Idem: sin objeto con un solo nodo ONOS.)*

**Fuera de alcance de la v1:** cambiar políticas, crear usuarios, tocar flujos, reiniciar servicios. La v1 es de lectura salvo la reparación manual de la sección 7. (En esta rama, posteriormente, sí se agregaron varias funciones de escritura — ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.)

## 2. De dónde salen los datos (lo que ya existe y lo que falta, diseño original de t14)

| Fuente | Qué da hoy | Qué falta |
|---|---|---|
| Policy Mapper (gateway, réplicas en t14) | `/sessions`, `/events`, `/health/ha`, `/portal/estado` | `/events` está **en memoria y por réplica** (pendiente conocido en t14): sin persistencia el panel vería eventos distintos según qué réplica conteste. En esta rama no hay réplicas: un solo mapper, un solo `/events`. |
| ONOS (REST, 3 nodos en t14; 1 nodo —ctrl-2— en esta rama) | `/devices`, `/links`, `/hosts`, `/flows/{switch}`, `/mastership/{switch}/master` | Ninguna lectura de flujos debe ir a un nodo que no es el maestro del switch (sin objeto con un solo nodo). |
| Vigilante | `/salud` (estado de una palabra) y el journal | **Un `/estado` JSON**: grafo vivo, raíz, árbol (padre de cada switch), puertos bloqueados por switch, último cambio con su motivo y un histórico corto de recálculos. Sin él, el panel solo puede mostrar texto. |
| Registrador de latencia (histórico de t14, 3 nodos) | líneas de ronda, `LENTO`, `VISTA_DESIGUAL`, `VISTA_IGUAL` | Sin objeto en el VNRT de un solo nodo de esta rama. |
| Switches (OVS) | `ovs-ofctl dump-flows` (por SSH) | Solo bajo demanda y por Ansible o una cuenta de solo lectura; nunca en un bucle. |
| App DHCP, medidores, R5 | `/hosts` de ONOS (IP, MAC, ubicación), logs, métricas de Prometheus/Grafana (R5) | Reutilizar Grafana para las series de tiempo; el panel enlaza, no duplica. |

## 3. Dónde vive el servicio (decisión abierta en t14, resuelta: el `server`)

Principio: **no compartir destino con lo que vigila.** Lo que más se quiere ver en una crisis es qué le pasa a ONOS o a un ctrl.

| Candidato | Medido o de diseño | Veredicto |
|---|---|---|
| Un `node-ctrl-N` | Ya con ONOS, Atomix, etcd y el mapper | **No.** Comparte destino con ONOS y le añade carga justo donde el 23-nov hubo atascos (t14, 3 nodos). |
| `switch-borde` | Ya hace de nodo de Ansible y de gateway del mapper | **No.** Un fallo por memoria ahí afectaría al switch de borde. |
| VM `server` | Fuera del camino de ONOS/Atomix; es donde vive el portal | **Candidata preferida, con condiciones:** (1) **acceso solo para el rol `superadmin`** (decisión del 23-nov, ver `DISENO_EXCEPCIONES_POR_SESION.md`): como el equipo dedicado está en la red de datos, el panel escucha en la IP de servicios y R2 lo restringe a ese rol; la interfaz de gestión solo la usa el panel para hablar con ONOS y el mapper, así que hace de **puente entre las dos redes**; (2) es un elemento de las pruebas de autorización y puede reiniciarse o reconfigurarse; (3) si el portal vive ahí, panel y portal comparten destino. **Resuelto el 24-nov (t14):** vive en el `server`. En esta rama sigue siendo así (`deploy/vnrt/panel_instalar.yml`, ver `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md` §6 bis). |
| Una VM nueva | No hay: la slice son VM fijas | Es lo ideal en una red real (plano de gestión aparte). |

## 4. Arquitectura

```
fuentes (mapper, ONOS, vigilante, registrador, OVS) --> agregador --> API --> navegador
                                          \--> SQLite (histórico corto de eventos y recálculos)
```

- **Un solo agregador** consulta cada pocos segundos y **cachea**; los navegadores leen de la caché. La lección de R5 (unas 10 llamadas a ONOS por consulta de Prometheus, cada 5 s, desde dos sensores) es que no se debe consultar ONOS una vez por navegador ni por gráfica.
- **Las lecturas de flujos de un switch van a su nodo maestro** (`GET /mastership/{switch}/master`), con caché corta. *(En esta rama, con un solo nodo ONOS, el maestro es siempre el mismo: la lógica queda pero sin ambigüedad que resolver.)* Las lecturas remotas son las que se atascaron el 23-nov en t14.
- **Presupuesto de carga:** una ronda completa del agregador no debe pasar de unas pocas peticiones por segundo al clúster; todo lo caro (flujos de un switch, comparación con OVS) es **bajo demanda y de uno en uno**.
- **El árbol se dibuja en el navegador** (SVG a partir del JSON del vigilante): puertos bloqueados en rojo, raíz marcada, y un paso a paso del último recálculo (qué cable cayó, qué reglas se quitaron y se añadieron).
- Estado crítico: ninguno. Si el servicio se cae, la red no lo nota. Se puede levantar una segunda instancia sin coordinación (el histórico se pierde, lo demás no).

## 5. Pantallas de la v1 (solo lectura)

1. **Resumen:** switches (disponibles, maestro), enlaces, salud de ONOS, mapper, vigilante, DHCP; avisos activos.
2. **Sesiones y eventos:** usuarios en sesión (usuario, rol, MAC, IP, switch y puerto, método, antigüedad) y la línea de eventos con filtros.
3. **Vigilante:** árbol dibujado, puertos bloqueados, histórico de recálculos y su causa.
4. **Vistas de ONOS:** por switch, qué dice cada nodo. *(Sin objeto con un solo nodo en esta rama.)*
5. **Reglas de los switches** (sección 6).
6. **Latencias:** las del registrador, o un enlace a Grafana.

## 6. Reglas de los switches con filtros

- **Fuente:** `GET /flows/{switch}` del maestro, con caché de 5 a 10 s. **Comparar con el propio switch** (`ovs-ofctl`) solo bajo demanda, con un botón «verificar en el switch» (ha habido sesiones cuyo flujo 40001 faltaba en ONOS y flujos que el switch tenía y ONOS no).
- **Filtros:** switch, tabla (0, 10, 20, 40, 50, 60, 61, 99…), prioridad (valor o rango), quién la instaló (`appId`: vigilante, R2, gateway-arp, DHCP, medidores, espejo de R5), campos de coincidencia (puerto de entrada, MAC origen/destino, IP, puerto TCP/UDP, VLAN), tipo de acción (salida, goto, meter, descarte), estado (ADDED, PENDING_ADD…) y contadores (solo las que han visto paquetes).
- **Explicación de cada regla conocida:** un catálogo prioridad/tabla → significado, tomado de `docs/DISENO_FASE_E.md` y `overlays/prioridades.yaml` («40001 en la tabla 0: sesión 802.1X de este equipo», «40500: DHCP al controlador», etc.). Es lo que más ayuda a un administrador.
- **Límites:** paginación y un tope por consulta (con la capa 3 hay como mucho unos cientos de reglas por switch, pero el panel no debe asumirlo); si ONOS tarda, mostrar el dato en caché marcado como antiguo.

## 7. Reparación manual de una vista desigual

> **Sin objeto en esta rama:** diseño para el clúster ONOS de 3 nodos de t14. El VNRT de ctrl-2 único no tiene
> mastership que repartir ni vistas que puedan divergir entre nodos. Se conserva el razonamiento original.

Lo probado en vivo el 23-nov en t14: **dar el mando de un switch a otro nodo y devolverlo** hace que las réplicas vuelvan a ver ese switch disponible y lo conserven.

Flujo del botón, por switch y solo uno a la vez:

1. **Precondición:** el detector marca ese switch como `VISTA_DESIGUAL` desde hace más de la gracia, y no hay otra reparación en curso ni una hecha hace menos de 60 s.
2. **Confirmación** que muestra exactamente qué pasará (`device-role <switch> <nodo> master` y su devolución) y lo que ven los tres nodos antes.
3. **Ejecución:** mover el mando a un nodo distinto, esperar a que se asiente (~20 s) y devolverlo; verificar y mostrar lo que ven los tres nodos después.
4. **Si falla:** devolver el mando al nodo original y avisar; nunca reintentar solo.
5. **Auditoría:** quién, cuándo, qué switch, antes y después. Límite por hora.

La reparación **automática** no se hace ahora. Si se hace, que sea desde el vigilante, apagada por defecto, de un switch cada vez y solo con discrepancias que duren minutos; antes conviene ver con el detector cuántas veces ocurre de verdad.

## 8. Seguridad (pesa más que en el resto)

La página mostraría usuarios, MAC e IP de las sesiones: **datos personales de los estudiantes**.

- **Acceso solo para el rol `superadmin`** (rol nuevo): un equipo dedicado que se autentica por 802.1X y no entra por el portal. El panel no pide contraseña: consulta al mapper por la IP de origen de la conexión y deja pasar solo si esa sesión tiene el rol `superadmin`; R2 además abre su puerto únicamente a ese rol. Sin rol de solo lectura en la v1. Se audita con la identidad del equipo, su IP y su MAC.
- **Cómo se decide** (`decidir_acceso`, hoy en `apps/panel/datos.py` de esta rama): IP de origen de la conexión TCP (las cabeceras `X-Forwarded-For` se ignoran) → MAC por ONOS → sesión del mapper → rol. Se rechaza si el equipo no tiene sesión, si la IP la tienen dos MAC distintas (ambigua), si la sesión venció o si el rol no es el de administración. **Límite conocido:** la identidad por IP es tan fuerte como la protección contra suplantación de IP de la red de datos; la defensa real es que R2 abra el puerto del panel solo a ese rol (el flujo de sesión va por puerto y MAC), y el panel es la segunda barrera. Cada acceso permitido o denegado se registra con la IP y el motivo.
- **Editar:** en esta rama ya existen acciones de edición (roles propios, cuentas, excepciones — ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`) y exigen **siempre** el rol, también por el túnel local; el panel responde 405/403 a lo que no corresponde y deja constancia del intento.
- **TLS**, y el puerto del panel abierto en la red de datos **solo al rol `superadmin`** (R2). El acceso desde la gestión queda para operación y emergencia.
- Las acciones llevan token anti-CSRF y quedan en un registro de auditoría que el propio panel no puede borrar.
- Credenciales (ONOS, mapper, LDAP) en un archivo `0600` solo de root. Las contraseñas de laboratorio del repo hay que cambiarlas antes de usarlo fuera del laboratorio.

## 9. Qué hay que construir (lista original de t14)

| Pieza | Dueño probable | Notas |
|---|---|---|
| `/estado` del vigilante (grafo, árbol, bloqueados, histórico) | R2 | Pequeño, con pruebas sin red como el resto del vigilante. |
| Historial compartido de eventos del mapper | R1 | Sin objeto en esta rama: un solo mapper, un solo `/events`. |
| Servicio de solo lectura del registrador | R2 | Sin objeto en esta rama (sin clúster que registrar). |
| Agregador + API + caché + SQLite | por decidir | Procesos pequeños, sin dependencias pesadas. |
| Front (SVG del árbol, tablas con filtros) | por decidir | Servido por el mismo servicio. |
| Despliegue por Ansible | R2 | En esta rama: `deploy/vnrt/panel_instalar.yml` / `panel_config.yml`. |

## 10. Fases

1. **Lectura sin dibujo:** resumen, sesiones, eventos y vistas de ONOS, con el agregador y la caché. **HECHA y desplegada** en t14 y en esta rama.
2. **Vigilante y reglas:** `/estado`, el árbol dibujado y las reglas con filtros, políticas y archivos fijos. **Hecha y desplegada.**
3. **Reparación manual:** con auditoría y permisos. **Sin objeto en esta rama** (un solo nodo ONOS); en esta rama, en cambio, se construyeron las funciones de escritura de `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.
4. **Después:** acciones sobre sesiones, más fuentes.

## 11. Decisiones abiertas (estado al portar este documento)

1. **Dónde vive** (sección 3): resuelta — en el `server`.
2. **Quién mantiene qué:** el panel toca el mapper/LDAP, el vigilante/reglas y Grafana/espejo (R5).
3. **Historial de eventos del mapper:** sin objeto en esta rama (sin HA).
4. **¿REST o Karaf** para la reparación manual? — sin objeto en esta rama.
5. **Alcance de permisos:** resuelta el 23-nov en t14 — solo el rol `superadmin`; en esta rama se amplió con las funciones de `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.
6. **Fuente única de la política:** en esta rama hay un solo mapper con un solo `policy.yaml`: sin objeto la divergencia entre réplicas.
7. **¿Permisos por usuario?** — resuelta: ver sección 13 y `docs/DISENO_EXCEPCIONES_POR_SESION.md` (implementado en esta rama como excepciones por sesión).

## 12. Configuración estática y políticas (idea del equipo, 23-nov)

Que el panel muestre, y más adelante permita cambiar con cuidado, los archivos que gobiernan la red. Lo que hay hoy y cómo se recarga cada cosa (rutas de esta rama):

| Archivo | Qué gobierna | Quién lo lee | Cómo se recarga hoy |
|---|---|---|---|
| `overlays/r2-policy/policy.yaml` | `roles` (grupo → tabla/VLAN), `rules` (matriz rol → servicio), `services` (IP y puerto de cada servicio), `portal`, `ascenso`, `cuarentena`, `trusted`, `sin_usuarios` | el Policy Mapper (`policy_tables.cargar_politica`) al arrancar | **reiniciar el mapper**; `POST /policy/sync` solo reinstala las tablas en los switches |
| `overlays/r2-policy/policy.local.yaml` (no versionado) | lo propio de la slice (MAC del portal, IP del server, puertos de confianza, reenvío); se fusiona sobre `policy.yaml` | el mapper | reiniciar el mapper |
| `overlays/r2-policy/planes/vnrt_topologia14.json` | plan de subredes: gateways, ámbitos DHCP y su concesión, switches de cada subred | el vigilante y los generadores de la app DHCP y de `gateway-arp` | playbooks `65_vigilante.yml`, `82_dhcp_app.yml`, `76_gateway_arp.yml` |
| `overlays/r2-policy/planes/hosts_fijos_capa3.json` | hosts con IP fija (el `server`) y su ubicación | el vigilante | `65_vigilante.yml` (copia el archivo y reinicia el servicio) |
| Configuración JSON de las apps de ONOS (DHCP, gateway-arp, medidores) | ámbitos, gateways, tasas | las propias apps | `POST /onos/v1/network/configuration/apps/<app>` (playbooks 76, 82, 90) |
| Parámetros del vigilante (`estable`, `intervalo`, `olvidar_host`…) | tiempos de recálculo y olvido | la unidad del vigilante | `65_vigilante.yml` |
| LDAP (usuarios y grupos) y RADIUS | quién es cada persona y su grupo | mapper/RADIUS | semilla LDIF y el compose de `infra/ctrl` |

**Qué haría el panel:**
- **v1 (solo lectura):** cada archivo con su contenido vigente, qué significa cada sección y **qué hay de distinto entre lo desplegado y lo que está en el repo**.
- **Validar antes de aplicar:** reutilizar el código que ya existe (`cargar_politica`, `flujos_tabla_rol`, los generadores y la vista previa) para mostrar **qué reglas de OpenFlow se añadirían o quitarían en cada switch** al añadir o cambiar una política, sin instalar nada.
- **Editar (fase posterior):** flujo editar → validar → simular el cambio por switch → confirmar → aplicar → auditar y poder volver atrás. Es lo más delicado del panel: un `policy.yaml` mal editado puede dejar a todos sin acceso o abrir lo que no debe, y no hay recarga en caliente. En esta rama, las funciones de escritura que sí se construyeron (roles propios, cuentas, excepciones) siguen justamente ese patrón de validar antes de aplicar — ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.

## 13. Permisos para un usuario concreto (pregunta del equipo, resuelta en esta rama)

**Estado al diseñar esto (t14).** La política se decide por **rol**: el grupo LDAP del usuario llega por RADIUS como una VLAN, el flujo de sesión (tabla 0, prioridad 40001, `in_port` + `eth_src`) pone esa VLAN y salta a la **tabla de su rol**, y esa tabla solo mira **destino** (`VLAN_VID` + IP y puerto TCP del servicio). No mira quién es la persona.

| Opción | Qué hay que tocar | Cuándo conviene |
|---|---|---|
| **A. Un rol nuevo** (grupo LDAP + VLAN/tabla) | LDAP, RADIUS, `policy.yaml`, reiniciar el mapper y sincronizar | Una categoría que se repetirá. Para una sola persona es pesado y escala mal. |
| **B. Pasar al usuario a otro rol existente** | solo LDAP | **No recomendado:** da todos los permisos de ese rol. |
| **C. Excepción por sesión** | Mapper y generador de tablas | Un permiso puntual a una persona, a veces temporal. **Esta es la que se construyó.** |

**La opción C se implementó** como excepciones por sesión — diseño completo, fases y validación en vivo en `docs/DISENO_EXCEPCIONES_POR_SESION.md`. El refinamiento acordado el 23-nov (la excepción se define por **cuenta del portal**, no por MAC, y se aplica a la sesión de esa cuenta) y el formato de almacenamiento (lista en configuración, con el camino de grupos de permiso en LDAP dejado abierto) están documentados ahí mismo; la gestión desde el panel (alta con motivo y caducidad, lista de excepciones activas, baja manual) está en `docs/PANEL_ROLES_PERMISOS_CUENTAS.md`.
