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

No verificado hoy: h1 como docente (`profesor01`), corte de un cable con la capa 3, sesiones ausentes,
meters en acc-1 y de EAPOL, R5.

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
- Último commit (`d15462f`): **el LDAP real de ctrl-1/ctrl-2 no tiene cargada la base `dc=example,dc=org`**
  (`estructura.ldif` nunca se cargó). Bloquea probar 802.1X, portal y panel contra LDAP real. Decisión pendiente
  con el equipo antes de ejecutar ningún `ldapadd`. Importante: hoy `alumno01` autentica por 802.1X, así que hay
  que comprobar qué fuente usa el mapper para las MAC y ubicaciones (no verificado).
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
