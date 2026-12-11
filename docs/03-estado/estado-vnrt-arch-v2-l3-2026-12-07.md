# Estado del VNRT con `redesign/arch-v2`: capa 3 en ctrl-2 (7-dic-2026)

Qué se hizo hoy para dejar la red del VNRT al nivel de `topologia14-deploy` sobre la rama que está desplegada
(`redesign/arch-v2`), con **un solo controlador (ctrl-2)** y sin clúster. Incluye lo que falló y por qué, lo que
quedó validado en vivo y lo que **todavía falta levantar**. Lo marcado «no verificado» no se probó hoy.

## 1. Decisiones de partida

- `redesign/arch-v2` es lo que corre en el VNRT (layout `infra/ apps/ overlays/ tests/`). Se opera desde el
  borde (`switch-borde`, 10.20.11.14) y se despliega con los playbooks de `R1/deploy/topologia14` de la rama
  `topologia14-deploy`, sobrescribiendo el inventario: `-e onos_ip=192.168.201.2 -e '{"nodos_onos_ip":["192.168.201.2"]}'`.
- **Sin clúster ONOS y sin alta disponibilidad**: todo en ctrl-2 (ONOS, LDAP, RADIUS y Policy Mapper en Docker,
  `infra/ctrl/compose.yml`). El mapper se atiende directo en `http://192.168.201.2:5000`; la dirección del
  gateway `192.168.201.254:5000` (mapper HA) **ya no responde** y no hace falta.
- Código en ctrl-2: `/home/ubuntu/proyecto-sdn-redesign` (mapper = `apps/onos/policy_mapper`, política =
  `overlays/r2-policy`, montados como volumen). El clon `~/proyecto-sdn` de ctrl-2 y del borde está en
  `topologia14-deploy` (de ahí salen los playbooks y el código del vigilante).

## 2. Estado final verificado (7-dic, ~04:20 UTC)

| Pieza | Estado |
|---|---|
| ONOS en ctrl-2 | 14 enlaces dirigidos ACTIVE, 5 switches |
| Reenvío | **100 % por la tabla 60**: ya no queda ningún flujo con `OUTPUT NORMAL` en ningún switch |
| Vigilante | `vigilante-capa3` **principal y aplicando** en ctrl-2 (modo capa 3, 4 subredes); `vigilante` (L2) parado y deshabilitado |
| Apps ONOS (ctrl-2) | `org.campus.gatewayarp` ACTIVE (6 flujos ARP), `org.campus.dhcp` ACTIVE (el DHCP estándar quedó INSTALLED), `org.campus.meters` ACTIVE (solo DHCP en acc-2) |
| Hosts | h1 `10.0.1.100/24` y h2 `10.0.2.100/24` por DHCP (gateways `.254`, ruta `10.0.0.0/16`); el server tiene `10.0.0.10/.40/.50/.60` |
| Prueba R2 con 802.1X (h2, `alumno01`) | `10.0.0.40:8001` **succeeded**; `10.0.0.10:8001` y `10.0.0.50:8101` **timed out** (denegado por rol) |
| Tormenta | pps máximo por puerto 0,8–1,4 (umbral de alerta 500) en todas las mediciones; diagnóstico `95` sin tormenta |

Lectura de `nc`: `refused` o `succeeded` = el paquete llegó (permitido); `timed out` = la red lo descartó (denegado).
Con el servicio escuchando, lo permitido da `succeeded`, no `timed out`.

Actualizado más abajo (§10): h1 como docente, corte de cable, meters de DHCP y EAPOL en los dos accesos, rutas del
server persistentes y claves del agente quedaron hechos y validados. Sigue sin verificar: la sesión ausente con la
app `campus-dhcp` (falta configurar su presencia), el LDAP sin base y R5.

## 3. Qué se hizo, en orden

1. Revisión de solo lectura: había **dos vigilantes aplicando a la vez** (el L2 nuevo de arch-v2 y el capa 3
   viejo, respaldo de ctrl-3 y apuntando a los 3 ONOS del clúster). Se paró y deshabilitó el viejo.
2. Instalación de las apps ONOS con los playbooks `76_gateway_arp`, `82_dhcp_app` y `90_meters_app`
   (`-e confirmar=true`, `-e accion=instalar` según el caso).
3. `68_vigilante_capa3_servicio.yml --limit node-ctrl-2 -e rol=principal -e nodos_onos=http://localhost:8181`:
   primero solo avisando (con `-e quitar_aplicar=true`, porque la unidad vieja traía `--aplicar`), luego
   `-e aplicar=true`. Sin `--respaldo-de`.
4. Borrado de flujos viejos de R2 con `NORMAL` y `POST /policy/sync` (cores, acc-1 y acc-2; ver §4.2).
5. Cambio de código del vigilante (§5) y reinstalación.
6. Rutas de retorno en el server y confianza de los dos uplinks de los accesos (§4.3 y §4.4).
7. Renovación del DHCP de h2 (`sudo networkctl reconfigure ens4`) y reautenticación de h2 por la API local del
   agente (`POST http://127.0.0.1:8080/api/conectar {"usuario":"alumno01"}`).

Entre pasos se midió el pps con el script de §8 y se cortaba si algún puerto pasaba de 500.

## 4. Hallazgos (causa y arreglo)

### 4.1 Dos vigilantes aplicando a la vez
`vigilante.service` (L2, `--acceso`, :8099) y `vigilante-capa3.service` (`--subredes`, :8098) estaban activos
y con `--aplicar`. El segundo solo no actuaba porque era respaldo de ctrl-3 (en `estado: error`). Si ctrl-3
dejaba de responder asumía el mando sobre la misma tabla 60. **Nunca dos vigilantes aplicando.**

### 4.2 Flujos viejos de R2 con `NORMAL` que `policy/sync` no reemplaza
El `reenvio: core-1,core-2,borde,acc-1,acc-2` ya estaba en `policy.local.yaml`, pero cores y los puertos de
confianza de acc-1/acc-2 seguían con flujos de hace 23 h (`VLAN_POP + OUTPUT NORMAL`). ONOS conserva el mismo
identificador cuando solo cambia el tratamiento. Arreglo: borrar esos flujos por REST y relanzar `/policy/sync`:

```bash
curl -s -u onos:rocks http://192.168.201.2:8181/onos/v1/flows | python3 -c 'import sys,json; [print(f["deviceId"], f["id"]) for f in json.load(sys.stdin)["flows"] if f["appId"].endswith("r2") and "NORMAL" in json.dumps(f["treatment"])]' | while read d i; do curl -s -u onos:rocks -X DELETE "http://192.168.201.2:8181/onos/v1/flows/$d/$i" -o /dev/null -w "$d $i -> %{http_code}\n"; done; curl -s -X POST http://192.168.201.2:5000/policy/sync
```

Tras el sync, los núcleos solo llevan 4 flujos de R2 (confianza y LLDP): el control por rol vive en los accesos.
Corte de unos segundos por switch al borrar. Para ver si queda alguno: contar flujos cuyo tratamiento contenga `NORMAL`.

### 4.3 La vuelta de la capa 3 se perdía en el uplink sin confianza
`policy.local.yaml` (solo existe en ctrl-2) tenía `"of:0000e6925d87354b": [2]` y `"of:0000766a0c84c741": [2]`
(acc-1 y acc-2, «un solo puerto para evitar el lazo con core-2», pensado para cuando el reenvío era `NORMAL`).
La respuesta de core-1 a h2 entra por el puerto 3 de acc-2; sin regla de confianza no llegaba a la tabla 60 y
la entrega `/32` de h2 quedaba en 0 paquetes. Arreglo: `[2, 3]` en ambos accesos (copia previa en
`/home/ubuntu/policy.local.yaml.bak`), reinicio de `policy_mapper` y `/policy/sync`. Con todos los switches
en la tabla 60 y sin `NORMAL`, confiar en los dos uplinks no puede formar lazos; la tormenta anterior
(sesión del 5-dic) vino de combinar esa confianza con `NORMAL`. **Reiniciar el mapper tira las sesiones activas:
hay que reautenticar los hosts.**

### 4.4 El server con varias IP (`.10/.40/.50/.60`) y rutas de retorno
- Los servicios de arch-v2 están en `10.0.0.40` (8001, biblioteca virtual) y `10.0.0.50` (8101, notas…); el
  vigilante solo conocía `10.0.0.10`. El tráfico a `.40`/`.50` caía en el descarte `10.0.0.0/8` (prio 130) de core-1.
- El server no tenía ruta de retorno hacia `10.0.1.0/24` y `10.0.2.0/24`: contestaba por la red de gestión.
  Puesto a mano (**no persistente**, se pierde al reiniciar la VM):

```bash
sudo ip route replace 10.0.1.0/24 via 10.0.0.254 dev ens4
sudo ip route replace 10.0.2.0/24 via 10.0.0.254 dev ens4
```

### 4.5 Otras observaciones
- ONOS conserva IP viejas de hosts (`10.0.0.192`/`.193` de la concesión anterior); no generan reglas porque el
  vigilante descarta IP de una subred que no cuelga de ese switch y puerto (ahora además elige la IP que encaja).
- `/onos/v1/hosts` ubica al server en acc-1 puerto 2 (es el troncal); la ubicación real es core-1 puerto 5.
  Cruzar siempre con `/onos/v1/links`.
- La variante `docs/AVANCE_VIGILANTE_2026-12-06.md` (de Gabriel) cubre el L2 proactivo y la activación por
  etapas; este documento es la continuación (capa 3).

## 5. Cambios de código (en `topologia14-deploy`, commit `4b871b5`)

- `R2/policy/capa3.py`: una entrega `/32` por cada IP del host en su subred.
- `R2/policy/recalculo.py` (`hosts_con_ip`): elige la IP que encaja con el switch y puerto del host (ignora
  concesiones viejas de otra subred) y devuelve `ips_plan` con todas las de esa subred.
- `R2/policy/hosts_fijos.py` y `R2/policy/planes/hosts_fijos_capa3.json`: `ips` (lista); el server declara
  `.10`, `.40`, `.50` y `.60`.
- Pruebas nuevas: 3; suite de `R2/policy` en 528 pruebas pasando.
- **Hay que llevar esto a `overlays/r2-policy` de `redesign/arch-v2`** (hoy ctrl-2 usa `/opt/vigilante`
  copiado por el playbook 68, que viene de `topologia14-deploy`).

Cambios en ctrl-2 **sin versionar**: `policy.local.yaml` (confianza `[2, 3]`, `reenvio: core-1,core-2,borde,acc-1,acc-2`);
rutas del server; `/etc/vigilante/{plan_capa3.json,hosts_fijos_capa3.json}` (los copia el playbook 68).

## 6. Qué falta levantar (comparación arch-v2 vs topologia14-deploy)

| Pieza | topologia14-deploy | arch-v2 hoy | Acción |
|---|---|---|---|
| Intentos fallidos / bloqueo (`intentos.py`) | sí | **no** (0 apariciones en el mapper) | Portar; validar el bloqueo en vivo |
| Sesión ausente (`/sessions/ausente`, presencia de la app DHCP) | sí | **no** | Portar mapper + configuración de presencia de `campus-dhcp` |
| Superadmin (matriz propia, equipo dedicado 802.1X) | sí | **portado el 6-dic por Gabriel** (`policy.yaml`, `rol_de_802_1x`) | Validar en vivo: el equipo superadmin no está elegido y el LDAP de ctrl-2 **no tiene cargada la base** (ver §7) |
| Excepciones por sesión (`excepciones.py`) | sí | portado (tests propios) | Validar en vivo (portal de ascenso + `/panel/excepciones`) |
| Panel de administración | `R2/panel_accesos` | **sí**, dentro del mapper (`/panel/*`, `panel_static`) | Validar login por grupo y comparación de flujos reales |
| 802.1X agente/suplicante en hosts | playbook `72_suplicante.yml` | solo `tests/playground/agente_802_1x` (marcado como no desplegado) | Hoy se usa el playbook 72 de topologia14; portar al layout nuevo o documentarlo |
| Alta disponibilidad del mapper (`mapper-ha`, `ha_*.py`, etcd, gateway .254, `r2_transport`) | sí | **no hace falta**: sin clúster | No portar; quitar referencias (`controller_ip=192.168.201.254` en el agente → `192.168.201.2`) |
| Playbooks de despliegue (65/68/76/82/90/72/95…) | sí (`R1/deploy/topologia14`) | **no existen** en arch-v2 | Portar a `infra/` o fijar un procedimiento único con el `-e` de este documento |
| Apps ONOS (gateway-arp, campus-dhcp, campus-meters) | sí | fuentes y `.oar` presentes en `apps/onos/` | **Instaladas hoy en ctrl-2** (meters: solo DHCP en acc-2; faltan acc-1 y EAPOL) |
| Vigilante capa 3 + tasas por puerto | sí | código portado; capa 3 desplegado hoy desde topologia14 | Sincronizar `/opt/vigilante` con el repo; confirmar `tasas_puertos` (no se usó) |
| R5 (IDS/War Room, reglas de perímetro en tabla 60) | War Room y `integrador` recientes | `apps/ids` (integrador, suricata) | No verificado: decidir si se despliega y comprobar que usa la tabla 60 |
| Persistencia | netplan del server (`75_server_ip_persistente`) | — | Rutas del server en netplan; el script de pps en `/tmp` del borde se pierde |

## 7. Lo que dejó documentado Gabriel (osamita2507) en `redesign/arch-v2`

- `docs/AVANCE_VIGILANTE_2026-12-06.md`: portado el reenvío proactivo y `vigilante.py`; `reenvio` acepta una lista
  de switches; activación por etapas (cores y borde, luego acc-1 y acc-2) con mediciones de pps; hallazgo de que
  reiniciar `policy_mapper` tira las sesiones; el despliegue viejo en `/opt/vigilante` y `/etc/vigilante`.
- `docs/PENDIENTES_PORTAL_SUPERADMIN_2026-12-06.md`: estado del portal, rol superadmin, panel y excepciones. Su
  primera parte dice que «no existen»; los **addendums** del mismo archivo lo corrigen (adoptó el diseño de
  topologia14-deploy el 6-dic). Leer los addendums primero.
- Último commit (`d15462f`): anotó que el LDAP de ctrl-1/ctrl-2 no tenía la base `dc=example,dc=org`. **Comprobado el
  7-dic: el LDAP de ctrl-2 SÍ la tiene** (`ou=users`, `ou=groups`, `ou=devices`, 7 usuarios y 4 grupos del
  `estructura.ldif`), así que no hay que cargar nada en ctrl-2. La nota puede referirse a ctrl-1.
- El `README.md` raíz describía la estructura vieja; ya se actualizó.

## 8. Comandos útiles

Medidor de tormenta (se guarda en el borde como `/tmp/pps.py` y se lanza con `ssh ubuntu@192.168.201.2 python3 - < /tmp/pps.py`):

```python
import json, time, base64, urllib.request
def g():
    r = urllib.request.Request('http://localhost:8181/onos/v1/statistics/ports')
    r.add_header('Authorization', 'Basic ' + base64.b64encode(b'onos:rocks').decode())
    return json.load(urllib.request.urlopen(r))['statistics']
def t(s):
    return {(d['device'][-4:], p['port']): p['packetsReceived'] + p['packetsSent'] for d in s for p in d['ports']}
a = t(g()); time.sleep(5); b = t(g())
r = sorted(((b[k] - a[k]) / 5.0, k) for k in b if k in a)[::-1]
print('pps maximo por puerto (5 s):')
for v, k in r[:6]: print('  %7.1f  sw..%s puerto %s' % (v, k[0], k[1]))
print('ALERTA tormenta' if r[0][0] > 500 else 'sin tormenta (max < 500 pps)')
```

- Vigilante: `systemctl status vigilante-capa3`, `journalctl -u vigilante-capa3 -n 40 --no-pager`; freno de emergencia:
  `touch /etc/vigilante/desactivar` (el vigilante deja de aplicar); retroceso a L2: `systemctl disable --now
  vigilante-capa3; systemctl enable --now vigilante`.
- Sesiones: `curl -s http://192.168.201.2:5000/sessions`. Hosts de ONOS: `curl -s -u onos:rocks http://192.168.201.2:8181/onos/v1/hosts`.
- Direcciones: ctrl-2 `192.168.201.2`, h1 `.21`, h2 `.22`, server `.23`; puertos del VNRT por `10.20.11.14`.

## 9. Próximos pasos propuestos

1. Probar h1 como docente (`72_suplicante.yml -e identidad=profesor01`): el 8101 en `10.0.0.50` debe dar `succeeded`.
2. Persistir las rutas del server (netplan) y probar un reinicio.
3. Probar el corte de un cable (`80_caida_cable.yml`) y el diagnóstico `95`; anotar el tiempo de recuperación.
4. Resolver el LDAP sin base (decisión del equipo) antes de validar superadmin, portal y panel.
5. Portar a arch-v2: `intentos.py`, sesión ausente, los cambios del vigilante (§5), la plantilla de
   `policy.local.yaml` con confianza `[2, 3]` y los playbooks (o documentar el procedimiento único).
6. Activar los meters en acc-1 y EAPOL, repitiendo la medición de pps.
7. Decidir qué pasa con R5 en este despliegue.

## 10. Actualización posterior (7-dic, tarde): lo que quedó hecho y validado

Todo con mediciones de pps (siempre por debajo de 4 pps por puerto) y con OK paso a paso.

| Qué | Resultado |
|---|---|
| Código de arch-v2 en ctrl-2 | El clon de ctrl-2 estaba «13 por delante, 16 por detrás» por historial reescrito (los 13 eran la reestructuración del 27-nov con otros hashes) y con `policy_tables.py` sin commit (el reenvío proactivo, ya subido por Gabriel). Copia en la rama local `backup-ctrl2-7dic` y `git stash`; luego `git reset --hard origin/redesign/arch-v2` (927a997). `policy.local.yaml` no se perdió (no versionado). |
| Mapper nuevo en ctrl-2 | Arranca limpio. `POST /sessions/ausente` sin clave → 403 (desactivado hasta definir `PRESENCIA_TOKEN`). Portal: 5 intentos fallidos → `401`, el sexto `429`. `policy/sync` instala 49 flujos (borde) y 53 (accesos). |
| Roles con capa 3 | h2 `alumno01`: 8001 (`10.0.0.40`) `succeeded`, 8101 y `10.0.0.10:8001` `timed out`. h1 `profesor01`: 8001 y 8101 (`10.0.0.50`) `succeeded`, 8102 `timed out`. |
| Corte de cable (`80_caida_cable.yml`, acc-1 puerto 2) | 144 pruebas, 142 OK: **2 s sin servicio**; el vigilante detectó y aplicó en 2 s; al subir el cable no hubo corte (espera de 15 s). Diagnóstico `95` limpio después. Antes era de ~3 s. El playbook se adaptó (`srv_ip`, `host_vigilante`, `succeeded` como acceso válido; commit 6e6521d). |
| Meters (DHCP + EAPOL) en acc-1 y acc-2 | `emparejamiento=OK`, `reglas=2 medidores=2` por acceso (EAPOL 20 pps ráfaga 20, prio 50010; DHCP 10 pps ráfaga 10, prio 40510). Reautenticación de h1 y h2 con EAP-TLS dentro del límite. |
| Rutas del server persistentes | `/etc/netplan/61-rutas-ens4.yaml`: `10.0.0.0/16 via 10.0.0.254` (la misma ruta que reparte el DHCP a h1 y h2). Va aparte de `60-datos-ens4.yaml` (que tiene las 4 IP) y se validó con `netplan generate`. No se probó con un reinicio de la VM. |
| Claves del agente | En ctrl-2 **no existía `infra/ctrl/.env`**: el mapper tenía `AGENTE_TOKEN`, `PORTAL_TOKEN` y `PRESENCIA_TOKEN` vacíos y el logout de los agentes daba 403. Se copiaron las tres de `R1/deploy/.env` de ctrl-1 (sin mostrarlas, por un temporal con `umask 077` y `shred`; mismo hash en ambos lados). Tras recrear el mapper: `POST /sessions/logout` → 200 y flujo de sesión eliminado. El archivo no se versiona. |

### Lo que hay que saber para repetirlo
- `docker compose up -d policy_mapper` desde `infra/ctrl` (proyecto `ctrl`) lee `.env`; `docker restart` no relee variables.
- No encadenar dos `ssh` con contraseña en una tubería: se pisan en la terminal. Pasar por un archivo temporal (`scp`).
- Las rutas del server son de **sistema operativo** (a qué vecino manda sus respuestas); las del vigilante son flujos de los switches. Las dos hacen falta: el server tiene IP fija y no recibe la ruta por DHCP.

### Pendiente (actualizado)
1. ~~Presencia de `campus-dhcp`~~ **hecho**: config publicada a mano (el playbook 86 está atado a ctrl-1); al bajar `ens4` de h2 el mapper recibe `POST /sessions/ausente` (200) y cierra la sesión en ~3 min. Ver `docs/PROCEDIMIENTO_LEVANTAR_VNRT_ARCH_V2_CTRL2.md`.
2. Validar superadmin, excepciones y el panel contra el LDAP real de ctrl-2 (la base existe; el equipo superadmin dedicado aún no se eligió).
3. Portar los playbooks de despliegue y el agente 802.1X al layout de arch-v2, o fijar un procedimiento único.
4. Decidir R5 en este despliegue y comprobar que sus reglas usan la tabla 60.
5. Prueba de reinicio del server (persistencia de netplan) y del vigilante (`vigilante-capa3` está habilitado).

## 11. Panel y superadmin (7-dic, noche): hecho y validado

| Qué | Resultado |
|---|---|
| Panel v1 de solo lectura (`R2/panel`, servicio `panel-red` en el server) | Reinstalado para ctrl-2 único: mapper `192.168.201.2:5000`, vigilante `ctrl2`, un nodo de ONOS; se quitó de la pantalla lo del clúster (tabla y tarjeta de nodos, pestaña «Vistas de ONOS»). Resumen: 5/5 switches, mapper «listo», 0 avisos. |
| Comparación de flujos | «coinciden N; faltan 0 y sobran 0» en los cinco switches. Hicieron falta tres arreglos del panel: calcular lo esperado con el `policy_tables` que corre el mapper (`PANEL_CODIGO_POLITICA`, el clon del borde es de otra rama), tolerar que falte `httpx` en el borde y tratar la VLAN «sin etiqueta» escrita como `65535` (política) y `-1` (ONOS) como lo mismo; las tablas de rol se muestran con un switch de acceso real. En los cores se retiraron 14 flujos sobrantes de R2 (DHCP, cuarentena y descartes de las tablas 10 a 99) que quedaban de cuando llevaban tablas completas. |
| Superadmin (equipo `superadmin01`, opción A) | Un namespace `sa` con macvlan sobre `ens4` de **h2** (MAC `02:5a:d0:00:00:02`, sw-acc-2 puerto 1): EAP-TLS correcto, sesión `Superadmin`, VLAN 45; no toca al agente ni a la sesión de `alumno01`. La IP la da el **DHCP** (`campus-dhcp`) tras el 802.1X (`10.0.2.101`); no hay entrada en `hosts_fijos`. |
| Certificado | Serie **0A** (el 09 de la emisión del 24-nov se revocó: su clave privada se había perdido). Archivos en el borde en `/home/ubuntu/superadmin-certs` (fuera del repo, clave aleatoria); la base pública de la CA está en el repo (`index.txt`, `serial`, `0A.pem`). |
| LDAP y RADIUS | `uid=superadmin01` (MAC, `of:0000766a0c84c741`, puerto 1) y grupo `cn=superadmin` cargados en ctrl-2; la rama `superadmin` de RADIUS estaba solo en topologia14 y se portó a `apps/radius` de arch-v2 (imagen reconstruida; `alumno01` y `profesor01` reautenticaron sin problema). |
| Control de acceso al panel | Con el panel escuchando en `0.0.0.0:8480`: desde el namespace del superadmin `HTTP 200`; desde h2 (alumno) y h1 (docente) `timed out` (la red lo descarta: solo el superadmin tiene `admin_panel` en `10.0.0.50:8480`). |

### Cómo ver el panel
- **Solo lectura (emergencia, sin identidad):** en el PC `ssh -L 8480:127.0.0.1:8480 -p 5823 ubuntu@10.20.11.14` y `http://localhost:8480` (aparece «conexión local (emergencia, solo lectura)»).
- **Como superadmin:** el navegador del PC no es el superadmin, lo es el namespace de h2; hay que salir desde allí. `R1/deploy/topologia14/files/proxy_superadmin.py` (sin paquetes, `os.setns` de Python 3.12, solo loopback) se copia a h2 y se arranca con `sudo python3 /tmp/proxy_superadmin.py`; en el PC `ssh -L 8490:127.0.0.1:8490 -p 5822 ubuntu@10.20.11.14` y `http://localhost:8490`. El panel lo ve con la IP y la sesión del superadmin. Ctrl+C cierra el puente; mientras esté abierto, quien tenga terminal en h2 puede usarlo como superadmin (ya podía entrar al namespace siendo root).
- **Interfaces de los hosts:** h1 `-L 8081:127.0.0.1:8080 -p 5821` y h2 `-L 8082:127.0.0.1:8080 -p 5822` (login manual de `profesor01` y `alumno01`).
- Aviso: el panel v1 es **solo lectura** también para el superadmin. Las excepciones por cuenta se editan en el panel de arch-v2 (`/panel/ui` del mapper, login LDAP con usuario y clave del grupo `superadmin`); falta fijar una clave conocida para `superadmin01` (la cargada es aleatoria).

### Para recordar
- `policy.yaml` figura «una sola copia» y `hosts_fijos_capa3.json` puede divergir hasta reinstalar el vigilante (68); es esperado.
- `dhclient` no puede escribir en `/run/r1-superadmin` por AppArmor: sus archivos van a `/run/dhclient-sa.pid` y `/var/lib/dhcp/` (corregido en `110_superadmin_equipo.yml`; la IP se libera con `-e accion=parar`). El equipo arrancado antes de ese arreglo no tiene pid; reiniciarlo con `parar` y `arrancar` lo regulariza.

### Pendiente (actualizado)
1. Probar `110_superadmin_equipo.yml -e accion=parar` y `arrancar` con el arreglo de `dhclient`.
2. Panel con edición de arch-v2: fijar una clave conocida para `superadmin01` (`ldappasswd`) y validar excepciones por cuenta en vivo.
3. ~~Portal cautivo (invitado y ascenso)~~ **hecho el 8-dic por osamita2507**: el portal apunta a ctrl-2 y `10.0.0.60:8080` (HTTPS), con login de invitado y ascenso alumno→docente probados; detalle en `docs/PENDIENTES_PORTAL_SUPERADMIN_2026-12-06.md`. Tras ese cambio hay que volver a correr `panel_config.yml` para que la comparación del panel use la política nueva.
4. Reinicio de ONOS (reinstalar las apps) y del server (netplan) sin probar.
5. Portar los playbooks y el agente 802.1X al layout de arch-v2, o mantener el procedimiento documentado. R5 no se trató aquí: su trabajo está en `docs/R5_DESPLIEGUE.md`.

## 12. 8 y 9-dic: portal, ascenso, panel con edición y roles propios (hecho y validado)

| Qué | Resultado |
|---|---|
| Equipos solo de alumno | h1 = `alumno01`, h2 = `alumno02`; el docente se obtiene por el ascenso del portal. Ciclo completo validado: subir a docente, usar `8101`, cerrar y volver a alumno |
| Casilla «Mostrar contraseña» | En el acceso y en el ascenso del portal |
| Servicios del servidor | Los publica Podman rootless; quedaron con unidades `systemd --user` y `Linger=yes` (no probado con un reinicio) |
| Flujos huérfanos | `policy/sync` no borra: 23 flujos del portal viejo se borraron por id; el panel quedó en 0 faltan y 0 sobran |
| Certificado usado en otro equipo | El mapper lo registra como «conflicto» y la página del intruso lo muestra; antes pasaba sin rastro |
| Agente 802.1X | No muestra como concedida la sesión de otra persona en la misma MAC; preselecciona la identidad propia del equipo |
| Panel con edición | Permisos por usuario con sus reglas visibles en los switches; roles propios; ajustes de los roles actuales; cuentas del portal; equipos con certificado; Políticas y Comparar en vivo. Ver `docs/PANEL_ROLES_PERMISOS_CUENTAS.md` |
| Superadmin | Reparado tras perder su flujo (cerrar sesión y volver a arrancar el equipo); un `dhclient` viejo retenía su interfaz |

### Hallazgos de esos dos días
- **`wpa_supplicant` suelto en h1** (lanzado a mano con `profesor01`): reautenticaba cada minuto y el mapper anulaba el ascenso. Se detecta con `ps -o pid,cmd -C wpa_supplicant`.
- **Desplegar el mapper:** `deploy_mapper_preserving_sessions.sh` usa `up -d` y no reinicia si solo cambió código montado; hay que usar `up -d --no-deps --force-recreate policy_mapper` tras el respaldo de sesiones.
- **La política local** (`policy.local.yaml`) con su propia sección `portal:` pisaba toda la de `policy.yaml`.
- **Sesión sin flujo:** el mapper la conserva y ONOS no la tiene; reautenticar no la repone.
- **Bloqueo por identidad ajena:** usar el certificado de un equipo en otro, con su dueño sin sesión, bloquea la MAC del intruso (lista negra de 600 s sin tráfico).

### Pendiente (actualizado)
1. Cuenta del portal con un rol propio, probada en la red real.
2. Reinicio de ONOS y del server.
3. Que `110_superadmin_equipo.yml -e accion=parar` lea la clave del agente de ctrl-2 (hoy la lee de ctrl-1).
4. «Denegar gana» de Sergio, aún sin portar a esta rama.
5. Roles por certificado dependen de que RADIUS acepte sin nombrar el rol: repetir la prueba si se reconstruye RADIUS.
