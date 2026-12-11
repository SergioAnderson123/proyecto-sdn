# Cómo levantar el VNRT con `redesign/arch-v2` en ctrl-2 (capa 3, un solo controlador)

Procedimiento verificado el 7-dic-2026, con los comandos exactos y en orden. Sin clúster ni alta disponibilidad: todo en
ctrl-2 (`192.168.201.2`). Se opera desde `switch-borde` (10.20.11.14). **Actualizado tras la unificación de
`topologia14-deploy` en esta rama**: los playbooks (antes en un clon aparte de `topologia14-deploy`) viven ahora en
`deploy/vnrt/` del mismo clon que el código del mapper y la política (`/home/ubuntu/proyecto-sdn-redesign`); ya no hace
falta un segundo clon ni los `-e carpeta_politica=.../codigo_politica=...` que pedía `panel_config.yml` para que el
código de política coincidiera con el del mapper — ahora son el mismo checkout.

Valor común de los `-e` de los playbooks: `-e onos_ip=192.168.201.2 -e '{"nodos_onos_ip":["192.168.201.2"]}'` (en adelante `$OJO`).
Todos se lanzan con `PLAYBOOK=<archivo> ./lanzar.sh ...` desde `~/proyecto-sdn-redesign/deploy/vnrt` y piden la
contraseña de ubuntu una vez. Mide la tormenta (script de `docs/ESTADO_VNRT_ARCH_V2_L3_2026-12-07.md` §8) antes y después
de cada paso; si un puerto pasa de 500 pps, frena.

## 0. Estado esperado de partida
- ctrl-2: contenedores `onos`, `ldap`, `radius`, `policy_mapper` (compose en `infra/ctrl`, proyecto `ctrl`).
- Clon de ctrl-2 igual que `origin/redesign/arch-v2` (`git status` limpio salvo `policy.local.yaml` y `infra/ctrl/.env`, que no se versionan).
- Los 5 switches con ONOS como controlador y 14 enlaces dirigidos `ACTIVE` (`GET /onos/v1/links`).

## 1. Archivos locales de ctrl-2 que NO están en Git
| Archivo | Qué lleva | Cómo se obtiene |
|---|---|---|
| `overlays/r2-policy/policy.local.yaml` | `trusted` (cores todo; acc-1 y acc-2 `[2, 3]`) y `reenvio: core-1,core-2,borde,acc-1,acc-2` | copiar `policy.local.yaml.example` |
| `infra/ctrl/.env` | `AGENTE_TOKEN`, `PRESENCIA_TOKEN`, `PORTAL_TOKEN` (las mismas que usan los agentes de los hosts) | copiar de `R1/deploy/.env` de ctrl-1 por un temporal (`scp`), sin mostrarlas; permisos 600 |
| `/etc/vigilante/` | `plan_capa3.json`, `hosts_fijos_capa3.json` | los copia el playbook 68 |
| `/etc/netplan/61-rutas-ens4.yaml` (server) | `10.0.0.0/16 via 10.0.0.254` | ver §6 |

Tras cambiar `.env` hay que **recrear** el mapper: `cd infra/ctrl && sudo docker compose up -d policy_mapper` (`docker restart` no relee variables).

## 2. Mapper y política
1. Ejecutar `bash infra/ctrl/deploy_mapper_preserving_sessions.sh`. Actualiza por fast-forward, contrasta `/sessions` con ONOS, guarda un snapshot con permisos 0600 en `/var/lib/sdn-policy-mapper/sessions.json`, recrea solo `policy_mapper` y exige igualdad exacta MAC/flow_id tras el arranque. Si el preflight falla, no recrea el contenedor; si el arranque no puede validar todas las sesiones, se detiene antes de borrar flujos.
2. El script termina con éxito solo si se conservan todas las sesiones del snapshot. La nueva sincronización del mapper corrige R2 de manera gradual; no se necesita forzar `/policy/sync`.
3. **Flujos viejos con `NORMAL`:** inventariar primero; no hacer borrado masivo. Un reemplazo requiere confirmar DPID, ID y tratamiento:
   ```bash
  curl -s -u onos:rocks http://192.168.201.2:8181/onos/v1/flows | python3 -c 'import sys,json; [print(f["deviceId"], f["id"], f.get("state"), f.get("priority"), json.dumps(f["treatment"], sort_keys=True)) for f in json.load(sys.stdin)["flows"] if f["appId"].endswith("r2") and "NORMAL" in json.dumps(f["treatment"])]'
   ```

## 3. Apps de ONOS (instalar en este orden, una vez por contenedor `onos` nuevo)
Las apps `.oar` se instalan por REST y viven en el contenedor de ONOS; si se **recrea** el contenedor `onos` hay que repetir este paso.
```bash
PLAYBOOK=76_gateway_arp.yml ./lanzar.sh $OJO
PLAYBOOK=82_dhcp_app.yml ./lanzar.sh -e confirmar=true $OJO
PLAYBOOK=90_meters_app.yml ./lanzar.sh -e accion=instalar -e confirmar=true -e solo=acc-1,acc-2 -e clases=dhcp,eapol $OJO
```
- `82` deja `org.onosproject.dhcp` en INSTALLED (dos servidores DHCP se pelean). Esperado: `org.campus.dhcp ACTIVE`, Gateway ARP con 6 flujos ADDED.
- `90`: `emparejamiento=OK`, `reglas=2 medidores=2` por acceso. Después reautenticar a los hosts (EAP-TLS debe caber en 20 pps de ráfaga).
- **Presencia de `campus-dhcp`** (el playbook 86 está atado a ctrl-1; se hace a mano desde `~/proyecto-sdn-redesign/overlays/r2-policy`):
  ```bash
  PRESENCIA_TOKEN=$(ssh ubuntu@192.168.201.2 "grep '^PRESENCIA_TOKEN=' /home/ubuntu/proyecto-sdn-redesign/infra/ctrl/.env | cut -d= -f2-") python3 generar_config_dhcp.py --plan planes/vnrt_topologia14.json --pm-url http://192.168.201.2:5000 --sondeo-lento 120 --salida /dev/shm/campus_dhcp_config_presencia.json
  curl -sS -f -u onos:rocks -X POST -H "Content-Type: application/json" --data-binary @/dev/shm/campus_dhcp_config_presencia.json http://192.168.201.2:8181/onos/v1/network/configuration/apps/org.campus.dhcp; shred -u /dev/shm/campus_dhcp_config_presencia.json
  ```
  Comprobación: la app tiene 2 flujos `ADDED` (`/onos/v1/flows/application/org.campus.dhcp`). Prueba: bajar `ens4` de h2 → a los ~3 min el mapper recibe `POST /sessions/ausente` (200) y cierra la sesión.

## 4. Vigilante (capa 3, un solo nodo)
```bash
PLAYBOOK=68_vigilante_capa3_servicio.yml ./lanzar.sh --limit node-ctrl-2
```
- El comando instala/arranca en modo **solo avisar**; no aplica cambios de flujos. Para que gestione la tabla 60, primero verificar que `vigilante` (L2) no tenga `--aplicar`; luego ejecutar con `-e aplicar=true`.
- `70_fase_e.yml` muestra por defecto una previsualización del `policy.local.yaml`; solo escribe respaldo y archivo con `-e escribir=true -e confirmar=true`. No reinicia el mapper.
- **Nunca dos vigilantes aplicando.** El L2 (`vigilante.service`) debe estar parado y deshabilitado (`sudo systemctl disable --now vigilante`).
- Freno: `touch /etc/vigilante/desactivar`. Retroceso a L2: `sudo systemctl disable --now vigilante-capa3; sudo systemctl enable --now vigilante`.

## 5. Hosts
- **DHCP:** h1 `10.0.1.100/24` y h2 `10.0.2.100/24` (gateways `.254`, ruta `10.0.0.0/16`). Para renovar: `sudo networkctl reconfigure ens4`.
- **Todos los equipos son de alumno.** El rol docente no entra por 802.1X: se obtiene en el portal con el **ascenso** desde un equipo ya autenticado como alumno. Reparto actual: **h1 = `alumno01`**, **h2 = `alumno02`** (valores por defecto del inventario de `topologia14-deploy`).
- **802.1X** (agente en modo manual): `PLAYBOOK=72_suplicante.yml ./lanzar.sh` (h1) y `PLAYBOOK=72_suplicante.yml ./lanzar.sh -e objetivo_host=h2-alumno` (h2). El inventario ya apunta el agente a ctrl-2 (`controller_ip=192.168.201.2`); con el valor viejo (`.254`) los avisos de cierre de sesión se pierden. Conexión por la API local, **primero h2 y luego h1** si se cambió de equipo alguna identidad:
  ```bash
  ssh ubuntu@192.168.201.22 "curl -s -X POST -H 'Content-Type: application/json' -d '{\"usuario\":\"alumno02\"}' http://127.0.0.1:8080/api/conectar"
  ssh ubuntu@192.168.201.21 "curl -s -X POST -H 'Content-Type: application/json' -d '{\"usuario\":\"alumno01\"}' http://127.0.0.1:8080/api/conectar"
  ```
  La respuesta `{"ok":true}` solo dice que el agente recibió la orden; la admisión se confirma en `/sessions` o `/events` y puede tardar (en una ocasión llegó en una reautenticación posterior). Desconectar: `POST http://127.0.0.1:8080/api/desconectar` (el mapper responde `POST /sessions/logout` 200 si las claves coinciden).
- **Ubicación en LDAP** (en ctrl-2; si no coincide, el mapper rechaza y bloquea la MAC): `alumno01` = `fa:16:3e:b6:96:08`, `of:0000e6925d87354b`, puerto 1; `alumno02` = `fa:16:3e:71:08:66`, `of:0000766a0c84c741`, puerto 1. Se comprueba con `sudo bash infra/ctrl/ldap-ubicacion.sh ver <usuario>`. Antes de mover una identidad de equipo, desconectar los dos y conectar primero el equipo que la deja (la tabla AAA de ONOS recuerda el último usuario de cada puerto).
- **Docente por el portal:** con el equipo autenticado como alumno, desde el PC `ssh -L 8443:10.0.0.60:8080 -p 5821 ubuntu@10.20.11.14` (h1; `-p 5822` para h2), abrir `https://localhost:8443` (certificado autofirmado) y ascender con `profesor01`.

## 6. Server (`192.168.201.23`)
- IP en `ens4`: `10.0.0.10/.40/.50/.60` en `/etc/netplan/60-datos-ens4.yaml`.
- **Ruta de retorno** (el server tiene IP fija y no la recibe por DHCP): `/etc/netplan/61-rutas-ens4.yaml`
  ```yaml
  network:
    version: 2
    ethernets:
      ens4:
        routes:
          - to: 10.0.0.0/16
            via: 10.0.0.254
  ```
  `sudo chmod 600` + `sudo netplan generate && sudo netplan apply`. Sin ella el server contesta por la red de gestión y las respuestas se pierden.

**Servicios `8001`-`8003` y `8101`-`8105`:** los publica **Podman rootless** del usuario `ubuntu` (los contenedores Docker con los mismos nombres no publican puertos). Hasta el 9-dic no volvían tras un reinicio. Se dejó preparado sin recrear nada, en el server:
```bash
mkdir -p ~/.config/systemd/user && cd ~/.config/systemd/user && for c in $(podman ps --format '{{.Names}}'); do podman generate systemd --name $c --files; done
systemctl --user daemon-reload && systemctl --user enable container-*.service
sudo loginctl enable-linger ubuntu
```
Comprobado: 8 unidades `enabled` y `Linger=yes`. **No probado con un reinicio.** Si se recrean los contenedores, hay que volver a generar las unidades. Para deshacer: `systemctl --user disable container-*.service` y `sudo loginctl disable-linger ubuntu`.

## 6 bis. Panel de la red (solo lectura, por túnel)
El panel v1 (`apps/panel`, ya en este mismo clon) corre en el server (`panel-red`, puerto 8480; en qué direcciones escucha lo decide `escuchar`). Con ctrl-2 único los playbooks ya traen los valores por defecto (mapper `192.168.201.2:5000`, vigilante `ctrl2`, un nodo de ONOS):
```bash
PLAYBOOK=panel_instalar.yml ./lanzar.sh -e escuchar=0.0.0.0     # 0.0.0.0: sirve al túnel de lectura (127.0.0.1) y al superadmin (10.0.0.50); solo 127.0.0.1 = solo el túnel; solo 10.0.0.50 = solo el superadmin
PLAYBOOK=panel_config.yml ./lanzar.sh
```
`panel_config.yml` ya no necesita `-e carpeta_politica=.../codigo_politica=...` ni un segundo clon de `topologia14-deploy`: el código de política que compara viene del mismo checkout que el mapper (no de otra rama con otro formato de `reenvio`/confianza), así que «faltan»/«sobran» ya refleja lo instalado de verdad sin ese `-e`.
Se mira desde tu PC con un túnel (`ssh -L 8480:127.0.0.1:8480 -p 5823 ubuntu@10.20.11.14`, luego `http://localhost:8480`). Las interfaces de los hosts, igual: h1 `-L 8081:127.0.0.1:8080 -p 5821` y h2 `-L 8082:127.0.0.1:8080 -p 5822`.
Esperado: 5/5 switches, vigilante `ctrl2` principal, Policy Mapper «listo» y 0 avisos. La pestaña Políticas lee la política de donde corre el mapper.

## 6 ter. Superadmin: equipo dedicado `superadmin01` en h2 (opción A: namespace con macvlan)
Identidad de EQUIPO (no de persona) con su MAC, su certificado y su suplicante, dentro de un namespace `sa` sobre `ens4` de h2 (sw-acc-2, puerto 1). No toca el agente ni la sesión de `alumno01`. Solo el rol `superadmin` (tabla/VLAN 45) alcanza `admin_panel` (`10.0.0.50:8480`).
1. **Certificado** (en el borde, fuera del repo; la CA es la misma de ctrl-2): `cd ~/proyecto-sdn-redesign/apps/radius/raddb/certs && ./emitir_cliente_nuevo.sh superadmin01 /home/ubuntu/superadmin-certs` (deja `.pem` y `.pass`; la clave es aleatoria y no se versiona).
2. **LDAP** (ctrl-2, con el LDIF de `overlays/r1-ldap/ldif/alta_superadmin_h2.ldif`; MAC `02:5a:d0:00:00:02`, switch `of:0000766a0c84c741`, puerto 1, grupo `superadmin`):
   `sed "s/__CLAVE__/$(openssl rand -hex 10)/" /home/ubuntu/proyecto-sdn-redesign/overlays/r1-ldap/ldif/alta_superadmin_h2.ldif | sudo docker exec -i ldap ldapadd -x -H ldap://localhost -D cn=admin,dc=example,dc=org -w admin`
3. **RADIUS** (rama `superadmin` de `apps/radius/raddb/sites-available/default`; sin ella el equipo recibe 403): en ctrl-2 `git pull`, luego `cd infra/ctrl && sudo docker compose build radius && sudo docker compose up -d radius`. Comprobar que `alumno01` y `profesor01` siguen autenticando.
4. **IP del equipo: por DHCP** (como h1 y h2), no fija: `campus-dhcp` se la da tras el 802.1X y ONOS y el vigilante la aprenden solos (no hay entrada en `hosts_fijos`). Con `-e sa_dhcp=false -e sa_ip=10.0.2.220/24 -e sa_gw=10.0.2.254` se usa una IP fija, y entonces sí habría que añadirla a `hosts_fijos`.
5. **Namespace en h2** (desde `~/proyecto-sdn-redesign/deploy/vnrt`):
   `PLAYBOOK=110_superadmin_equipo.yml ./lanzar.sh -e sa_host=h2-alumno -e sa_mac=02:5a:d0:00:00:02 -e accion=preparar -e confirmar=true` y luego igual con `-e accion=arrancar -e confirmar=true` (la IP se pide por DHCP solo si el 802.1X termina bien; si no, para y borra el namespace). `accion=estado` es de solo lectura; `parar` y `quitar` lo deshacen y liberan la IP.
6. **Panel** (visible solo para el superadmin, sin contraseña): `PLAYBOOK=panel_instalar.yml ./lanzar.sh -e escuchar=0.0.0.0` (el mismo de §6 bis: sirve al superadmin y conserva el túnel de lectura); sin ese `-e` solo se ve por el túnel de lectura. Comprobar desde el namespace: `sudo ip netns exec sa nc -zv -w 3 10.0.0.50 8480` (llega) y desde h1 o h2 (no llega: `timed out`).
Esperado: `/sessions` muestra `superadmin01@example.org` con VLAN 45 y rol Superadmin; las sesiones de los alumnos no cambian.
**Verlo en el navegador como superadmin:** el panel decide por la IP de origen, así que las peticiones tienen que salir del namespace. Copiar `files/proxy_superadmin.py` a h2 (`scp ... ubuntu@192.168.201.22:/tmp/`), arrancarlo (`sudo python3 /tmp/proxy_superadmin.py`, escucha en `127.0.0.1:8490`) y abrir desde el PC `ssh -L 8490:127.0.0.1:8490 -p 5822 ubuntu@10.20.11.14` y `http://localhost:8490`. El panel v1 es solo lectura también para el superadmin.
**Certificado:** si `emitir_cliente_nuevo.sh` dice que ya existe uno válido y no están los archivos, se revoca la entrada (`openssl ca -revoke <serie>.pem -keyfile ca.key -cert ca.pem -config ca.cnf -passin pass:whatever`) y se emite otro; luego se actualizan `index.txt`, `serial` y el `.pem` público en el repo. Antes de `git pull` en el borde hay que descartar los cambios locales de `index.txt`.
Marcha atrás: `110 ... -e accion=quitar`, quitar la entrada y el grupo del LDAP (`ldapdelete`) y, si hiciera falta, recrear RADIUS con la versión anterior del archivo.

## 6 quater. Permisos, roles propios, cuentas y equipos con certificado desde el panel (9-dic, validado en vivo)
Detalle, rutas, protecciones, comprobaciones y trampas en **`docs/PANEL_ROLES_PERMISOS_CUENTAS.md`**. Resumen para operar:
- Editar solo desde el equipo superadmin (puente `localhost:8490`) y con la clave de `superadmin01`; el túnel `8480` es de solo lectura. El panel reenvía al mapper, que valida y aplica.
- Se guardan fuera de `policy.yaml`, en el volumen del mapper: `excepciones.yaml` (`EXCEPCIONES_PATH`) y `roles.yaml` (`ROLES_PATH`, con los roles propios y los `ajustes` de los roles actuales). Borrar `roles.yaml` lo deja todo como estaba.
- Un rol por **certificado** no toca RADIUS: el equipo pasa al grupo LDAP `rol_<nombre>` y el mapper lo resuelve. Validado con `alumno02` (h2) y `alumno01` (h1).
- **Sin probar en la red real:** crear una cuenta del portal con un rol propio y subir un equipo con ella (solo pruebas automáticas).
- **Desplegar:** mapper con reinicio forzado (variables nuevas en `infra/ctrl/compose.yml`) y `panel_instalar.yml`; recargar el navegador con `Ctrl+F5`.
- `admin_panel` y `network_management` no se dan a ningún rol ni excepción.

## 7. Verificación (resultados esperados)
| Prueba | Esperado |
|---|---|
| `GET /onos/v1/links` | 14 enlaces `ACTIVE` |
| Flujos con `NORMAL` | ninguno |
| Alumno (h2, `alumno02`): `nc -zv -w 3 -s 10.0.2.100 10.0.0.40 8001` / `10.0.0.50 8101` | `succeeded` / `timed out` |
| Docente (h1 con `alumno01`, ascendido en el portal con `profesor01`): `10.0.0.40:8001`, `10.0.0.50:8101`, `10.0.0.50:8102` | `succeeded`, `succeeded`, `timed out` |
| Corte de cable (`PLAYBOOK=80_caida_cable.yml ./lanzar.sh -e accion=caida -e sw=acc-1 -e puerto=2 -e confirmar=true`; solo tras revisar el enlace redundante y con sesión activa) | ~2 s sin servicio; el playbook siempre vuelve a subir la interfaz |
| Diagnóstico `PLAYBOOK=95_diagnostico_lazos.yml ./lanzar.sh` | «Sin tormenta», 0 flujos con `NORMAL` |
| Portal: 6 intentos con clave mala (con `PORTAL_TOKEN` definido, la petición debe llevar `X-Portal-Token`; sin ella responde `403`) | 5 × `401`, luego `429` |
| `POST /sessions/ausente` sin clave | `403` |

Lectura de `nc`: `refused` o `succeeded` = llegó (permitido); `timed out` = la red lo descartó (denegado).

## 8. Trampas conocidas
- `dhclient` en un namespace no puede escribir su pid ni sus leases en `/run/r1-superadmin` (AppArmor): usa `/run/dhclient-sa.pid` y `/var/lib/dhcp/dhclient-sa.leases`.
- El panel v1 compara con el `policy_tables` del clon del borde si no se le pasa `-e carpeta_politica=...` (otra rama): sale «faltan» y «sobran» falsos.
- `docker logs onos` devuelve días de log y se cuelga: usar la API de ONOS (`/onos/v1/...`) o `docker logs --tail N` solo en el mapper.
- Dos `ssh` con contraseña en una tubería se pisan: pasar por un archivo temporal (`scp`).
- La consola Karaf (`ssh -p 8101`) puede dar «host key changed» tras recrear ONOS (es esperable; los playbooks usan `StrictHostKeyChecking=no`).
- Recrear o reiniciar el mapper a mano: usar el script de §2, que conserva las sesiones; si no las recupera, reautenticar a los hosts.
- El LDAP de ctrl-2 **sí** tiene la base `dc=example,dc=org` (7 usuarios y 4 grupos del `estructura.ldif`; comprobado el 7-dic). La nota de `d15462f` no aplica a ctrl-2.
- **`r1-portal` (el portal cautivo del server) no se actualiza solo con recrear ctrl-2:** su unidad de systemd (`/etc/systemd/system/r1-portal.service`) tiene su propio `MAPPER_URL`/`PORTAL_IP`/`PORTAL_PUERTOS` fijos, independientes de este procedimiento. Comprobado y corregido el 8-dic (apuntaba al viejo gateway HA de 3 nodos y a `10.0.0.10:8443`); debe decir `MAPPER_URL=http://192.168.201.2:5000`, `PORTAL_IP=10.0.0.60`, `PORTAL_PUERTOS=8080,8083` (los de `overlays/r2-policy/policy.yaml` → `portal.ip`/`portal.puerto`/`desvios`). `docs/PENDIENTES_PORTAL_SUPERADMIN_2026-12-06.md` tiene el detalle completo del hallazgo.
- **`policy.local.yaml` puede tener su propia sección `portal:` que sobreescribe TODA la de `policy.yaml`** (no solo `trusted`/`reenvio` como se creía) — revisarlo siempre que el portal falle de forma rara, antes de sospechar de la tabla 60 o del vigilante. Comprobado el 8-dic: tenía los valores viejos (`10.0.0.10:8443`), huérfanos de antes de corregir `r1-portal.service`.
- **`sudo docker compose up -d <servicio>` NO reinicia el proceso si compose no ve un cambio en la definición del servicio** — editar un archivo dentro de un volumen montado (como `policy.yaml`/`policy.local.yaml`) no cuenta como cambio, así que el contenedor se queda con la política vieja cargada en memoria sin ningún error visible (dice "Running", no "Started"). Usar `--force-recreate` (o `docker restart <servicio>`) para forzar la relectura. Comprobado el 8-dic con `policy_mapper`.
- **El portal real (`r1-portal`) habla HTTPS, no HTTP** — un `curl` de prueba sin TLS contra su puerto (p.ej. `http://10.0.0.60:8080/...`) se conecta a nivel TCP pero el server nunca responde (`curl: (52) Empty reply from server`), y ni siquiera queda en su log. Usar `https://` (con `-k`: certificado propio autofirmado). El puerto SSH del `server` (`192.168.201.23`) es el **5823** (`docs/Table_IP_Ports_VNRT.pdf`).
- **JSON con comillas anidadas por SSH desde PowerShell llega corrompido** (p.ej. `POST /api/conectar` del agente 802.1X, que exige `Content-Type: application/json`): ni `-d '{\"usuario\":\"x\"}'` ni la variante con backtick `` `" `` llegan bien al remoto (quedan barras invertidas literales o las comillas desaparecen). Fix: escribir el comando en un `.sh` en texto plano (LF, no CRLF — `sed -i 's/\r$//'` si se edita en Windows) y mandarlo por stdin con `Get-Content -Raw archivo.sh | ssh ... "bash -s"`; sin `-Raw`, PowerShell tuberea línea por línea y reinserta CRLF aunque el archivo esté en LF (bash falla con `$'...\r': command not found`). Comprobado el 8-dic probando el ascenso alumno→profesor.
- **`/policy/sync` instala lo que falta pero NO borra lo que la política dejó de pedir.** Al cambiar la sección `portal:` (u otra que cambie matches) quedan flujos de R2 huérfanos. Comprobado el 9-dic: el panel marcaba «sobran 9» en cada acceso, del portal viejo (`10.0.0.10`, puertos `8443`/`8083`), y había 5 más en el borde (23 en total). Arreglo: respaldar `GET /onos/v1/flows`, filtrar los de appId de R2 cuyo selector tenga esa IP y esos puertos, revisar la lista y borrar solo esos por `DELETE /onos/v1/flows/<dpid>/<id>` (nada de borrado masivo). Después, Flujos > Comparar en los **cinco** switches: quedó en 0 faltan y 0 sobran.
- **Ascenso que dura menos de un minuto:** comprobar `ps -o pid,cmd -C wpa_supplicant` en el host. El 9-dic había en h1 un `wpa_supplicant -B ... wpa_profe_01.conf` suelto, además del del agente; reautenticaba cada ~60 s y el mapper anula el ascenso cuando el equipo reautentica. Debe haber solo el del sistema (`-u -s`) y el del agente.
- **Probar el portal con `curl` directo (sin túnel), desde un host: usar el puerto 8080, NO 8443.** El servidor real escucha en `https://10.0.0.60:8080` (confirmado en `journalctl -u r1-portal`: "Portal cautivo en https://10.0.0.60:8080..."); el `8443` de §5 es solo el puerto LOCAL del túnel SSH en tu PC (`ssh -L 8443:10.0.0.60:8080 ...`), no existe como tal en el server. Confundir los dos puertos hace que `curl https://10.0.0.60:8443/` devuelva `000` (ni conecta) aunque el portal esté sano. Comprobado el 10-dic.
- **`deploy/vnrt/diagnostico_portal.yml` busca `policy.local.yaml` en una ruta vieja** (`/home/ubuntu/proyecto-sdn/overlays/r2-policy/...`, del clon anterior) y falla con "No such file or directory" aunque el archivo exista en `proyecto-sdn-redesign`. Es un bug del propio script (ruta hardcodeada), no indica un problema real del portal/política. Comprobado el 11-dic.
- **`deploy/vnrt/71_consulta_hosts.yml` reporta mal el cruce host↔sesión** ("con sesión y como host: 0" aunque sí haya equipos con ambos) porque el DPID que imprime para las sesiones sale mezclado con el puerto (`of:0000000000000en4` en vez del DPID real + `/1`), así que nunca empareja con el DPID de los hosts de ONOS. Verificar el cruce a mano (MAC por MAC) en vez de confiar en ese contador. Comprobado el 11-dic.
- **Desplegar código del mapper:** `deploy_mapper_preserving_sessions.sh` usa `up -d` sin `--force-recreate`; si solo cambió código montado, el proceso NO se reinicia aunque el script diga que todo está bien. Usado el 9-dic (en ctrl-2, sin equipos ascendidos en el portal): `git pull --ff-only`, `sudo python3 infra/ctrl/backup_mapper_sessions.py && cd infra/ctrl && sudo docker compose up -d --no-deps --force-recreate policy_mapper`. No usar `--remove-orphans` (existe el contenedor `r2-mab-vm`).
- **El respaldo aborta con «El flujo principal de <MAC> no está ADDED»:** el mapper tiene una sesión cuyo flujo ONOS ya no tiene (pasó con `superadmin01`; causa no determinada). Reautenticar no lo reinstala (responde «ya tiene esta misma sesión»): hay que cerrar la sesión (`110 ... -e accion=parar`) y arrancar de nuevo.
- **Superadmin no arranca: «RTNETLINK answers: Address already in use»:** un `dhclient` viejo retiene el namespace anterior con la macvlan. Buscarlo en h2 con `sudo ps -eo pid,lstart,cmd | grep '[s]a0'`, `sudo kill <pid>`, `sudo ip netns del sa`, `sudo systemctl reset-failed r1-superadmin-ns` y volver a arrancar.
- **Certificado de un equipo usado en otro:** desde el 9-dic el mapper registra un evento `conflicto` (sin lista negra) y la página del intruso muestra «Acceso denegado». Después, reconectar ese equipo con su identidad antes de reconectar el legítimo; comprobar `/onos/aaa/app/users` (si la identidad sigue en el puerto del intruso, el mapper lo pondría en lista negra 600 s).
- **Página del agente:** preselecciona la identidad propia del equipo (alumno01 en h1, alumno02 en h2) sin autenticar sola, y no muestra como concedida la sesión de otra persona en la misma MAC (p. ej. un invitado del portal). Se instala con `72_suplicante.yml`, que reinicia el agente y deja el equipo desconectado.
