# Comandos de la presentación final (R1 y R2)

Guion de comandos para demostrar **R1 (802.1X, portal y panel)** y **R2 (servicios por rol)** sobre la red de la rama `integracion/t14-arch-v2` (un solo controlador, ctrl-2). Pensado para tenerlo abierto durante la exposición.

- Los comandos de **PC** van en PowerShell. Los demás se ejecutan en el **borde** (`ssh ubuntu@10.20.11.14`), salvo que diga «en ctrl-2» o «en h1/h2».
- **Las claves no están en este documento.** Cuentas de prueba: `superadmin01`, `profesor01`, `profesor02`, `alumno01`, `alumno02`; la clave de cada una la conoce quien administra LDAP. La clave de la API de ONOS se guarda en el borde sin eco: `read -rsp 'Clave de la API de ONOS: ' K; echo; export K`.
- Operar la red completa: [`../02-despliegue/procedimiento-vnrt-ctrl2.md`](../02-despliegue/procedimiento-vnrt-ctrl2.md). Roles y permisos del panel: [`panel-roles-permisos.md`](panel-roles-permisos.md).

## 0. Antes de presentar

Tras reiniciar el VNRT, ONOS puede quedar en `503` (puerto 9876 ocupado) y arrastrar al mapper y a RADIUS. Se arregla con `docker restart onos` y esperar ~3 min.

**Contenedores de ctrl-2** (en ctrl-2): `onos`, `ldap`, `radius` y `policy_mapper` en `Up`, sin `Restarting`:

```bash
docker ps --format '{{.Names}} {{.Status}}'
```

**Sin suplicantes sobrantes** en h1 y h2 (debe decir `sin sobrantes`). Un `wpa_supplicant` suelto rompe la autenticación:

```bash
for h in 21 22; do ssh ubuntu@192.168.201.$h "hostname; pgrep -af '^wpa_supplicant .*-i ens4' || echo 'sin sobrantes'"; done
```

## 1. Interfaces de los hosts (802.1X)

Una ventana de PowerShell por túnel, abiertas durante toda la presentación.

**h1** (`alumno01`), en `http://localhost:8081`:

```powershell
ssh -L 8081:127.0.0.1:8080 -p 5821 ubuntu@10.20.11.14
```

**h2** (`alumno02`), en `http://localhost:8082`:

```powershell
ssh -L 8082:127.0.0.1:8080 -p 5822 ubuntu@10.20.11.14
```

Esperado al conectar: «Autenticado», rol Alumno, VLAN 20. Conectar **una sola vez** y esperar; primero h1 y después h2.

Si **Desconectar** no cierra la sesión en el panel, el agente había perdido su suplicante: pulsar **Conectar** y luego **Desconectar**.

## 2. Panel de la red

**Solo lectura**, en `http://localhost:8480`:

```powershell
ssh -L 8480:127.0.0.1:8480 -p 5823 ubuntu@10.20.11.14
```

**Superadmin** (edita roles, permisos y cuentas). El panel solo deja editar desde el equipo superadmin, que es un namespace de h2.

1. Levantar el equipo superadmin (borde):

```bash
cd ~/proyecto-sdn/R1/deploy/topologia14
```

```bash
PLAYBOOK=110_superadmin_equipo.yml ./lanzar.sh -e sa_host=h2-alumno -e sa_mac=02:5a:d0:00:00:02 -e accion=arrancar -e confirmar=true
```

Esperado: `EAP state=SUCCESS` y una IP `10.0.2.x`.

2. Abrir el puente y entrar en `http://localhost:8490` con el usuario `superadmin01` (PC):

```powershell
ssh -t -L 8490:127.0.0.1:8490 -p 5822 ubuntu@10.20.11.14 "sudo python3 /home/ubuntu/proxy_superadmin.py"
```

El superadmin **no arranca solo** tras un reinicio. Se levanta **después** de que `alumno02` esté conectado y estable.

## 3. Portal: ascenso a Docente

Con el equipo ya autenticado como alumno, el portal sube su rol a Docente con la cuenta personal de un profesor. Cuentas distintas en cada host: un profesor no puede tener dos sesiones a la vez.

**Desde h1** (`profesor01`), en `https://localhost:8443` (aceptar el certificado autofirmado):

```powershell
ssh -L 8443:10.0.0.60:8080 -p 5821 ubuntu@10.20.11.14
```

**Desde h2** (`profesor02`), en `https://localhost:8444`:

```powershell
ssh -L 8444:10.0.0.60:8080 -p 5822 ubuntu@10.20.11.14
```

Esperado: el host aparece como **Docente, VLAN 10**. Para volver a Alumno, cerrar sesión en el portal (no desconectar el 802.1X).

## 4. Validaciones del Policy Mapper

Dejar abierto el registro del mapper **en ctrl-2** (las líneas `GET /` son consultas del panel y se filtran):

```bash
docker logs -f --tail 200 policy_mapper 2>&1 | grep -v 'GET /'
```

Y, si se quiere ver RADIUS (en ctrl-2):

```bash
docker logs -f --tail 0 radius 2>&1 | grep --line-buffered -E "Access-Accept|Access-Reject|ERROR"
```

Antes de cada validación: **desconectar h1 y h2** en sus páginas (solo debe quedar el superadmin en **Sesiones**). Se prueba **de una en una**.

### Validación 1: certificado de otro equipo

1. En h2, elegir **`alumno01`** (el certificado de h1) y **Conectar**.

**Esperado:** «Acceso denegado» y un evento de **conflicto/rechazo** en el panel con lista negra sobre el puerto de h2. Si AAA aún recuerda al dueño: «Ubicación no autorizada… Posible clonación; lista negra 600 s». Sin ese recuerdo: «MAC registrada … distinta de la física; lista negra 300 s».

2. Quitar el bloqueo (ver §6) y desconectar.

### Validación 2: MAC clonada, dueño sin sesión

1. En **h1**, copiar la MAC de h2:

```bash
sudo ip link set ens4 down && sudo ip link set ens4 address fa:16:3e:71:08:66 && sudo ip link set ens4 up && ip -br link show ens4
```

2. En h1, elegir **`alumno02`** y **Conectar**.

**Esperado:** «Acceso denegado: Ubicación no autorizada, esperado `of:0000766a0c84c741:1`» (la de h2). El certificado es válido, pero el puerto no es el suyo. **No hay lista negra** y no se crea sesión.

3. Restaurar la MAC de h1:

```bash
sudo ip link set ens4 down && sudo ip link set ens4 address fa:16:3e:b6:96:08 && sudo ip link set ens4 up && ip -br link show ens4
```

### Validación 3: clon con el dueño conectado

1. **Conectar h2** (`alumno02`) y esperar a «Autenticado».
2. Copiar en h1 la MAC de h2 (mismo comando de la validación 2, paso 1).
3. En h1, elegir **`alumno02`** y **Conectar**.

**Esperado:** evento `conflicto` («Usuario o MAC con sesión activa… lista negra 600 s») y la **sesión de h2 intacta**, sola, en **Sesiones**. Con el mapper `540e3f4` ya no se crea una sesión fantasma en el puerto del dueño (pendiente de repetir en vivo).

La página de la copia puede mostrar «Autenticado»: identifica la sesión por MAC y la copia comparte la del dueño. La verdad está en el panel (eventos, sesiones y flujos).

4. Restaurar la MAC de h1 (comando de la validación 2, paso 3) y quitar el bloqueo (§6).

## 5. R2: servicios que llegan y servicios que no

**Matriz por rol** (puertos TCP de `overlays/r2-policy/policy.yaml`):

| Servicio | Destino | Alumno | Docente |
|---|---|---|---|
| `virtual_library` | 10.0.0.40:8001 | llega | llega |
| `learning_platform` | 10.0.0.40:8002 | llega | llega |
| `university_portal` | 10.0.0.40:8003 | llega | llega |
| `grade_system` | 10.0.0.50:8101 | no | llega |
| `student_records` | 10.0.0.50:8102 | no | no |
| `research_database` | 10.0.0.50:8103 | no | llega |
| `print_server` | 10.0.0.50:8104 | no | llega |
| `network_management` | 10.0.0.50:8105 | no | no |
| `admin_panel` | 10.0.0.50:8480 | no | no |

**Sondeo completo**, comparado con la matriz del rol de la sesión. Copiar el script a cada host (PC, desde la raíz del repositorio):

```powershell
scp -P 5821 "deploy\vnrt\files\sondeo_r2.sh" ubuntu@10.20.11.14:/home/ubuntu/
```

```powershell
scp -P 5822 "deploy\vnrt\files\sondeo_r2.sh" ubuntu@10.20.11.14:/home/ubuntu/
```

Y ejecutarlo **dentro de h1 y de h2** (la primera línea indica el rol detectado; la columna `COINCIDE` debe decir `OK`):

```bash
bash sondeo_r2.sh
```

**Solo con `nc`**, dentro del host:

```bash
for s in 10.0.0.40:8001 10.0.0.40:8002 10.0.0.40:8003 10.0.0.50:8101 10.0.0.50:8102 10.0.0.50:8103 10.0.0.50:8104 10.0.0.50:8105 10.0.0.50:8480; do nc -zv -w2 ${s%:*} ${s#*:} 2>&1 | tail -1; done
```

Un servicio bloqueado por la política da **`timed out`** (la tabla del rol descarta el paquete); `Connection refused` significaría que la red lo dejó pasar y el servicio no escucha. Probar primero con h1/h2 como Alumno y después con uno ascendido a Docente (§3).

## 6. Si algo falla

**El superadmin no llega al panel** (`timed out` en la ventana del puente): su flujo de sesión se perdió. Cerrar y reabrir (borde):

```bash
cd ~/proyecto-sdn/R1/deploy/topologia14
```

```bash
PLAYBOOK=110_superadmin_equipo.yml ./lanzar.sh -e sa_host=h2-alumno -e sa_mac=02:5a:d0:00:00:02 -e accion=parar -e confirmar=true
```

```bash
PLAYBOOK=110_superadmin_equipo.yml ./lanzar.sh -e sa_host=h2-alumno -e sa_mac=02:5a:d0:00:00:02 -e accion=arrancar -e confirmar=true
```

**El puente da `Address already in use`:** queda uno viejo en h2. Cerrarlo y volver a lanzar el puente de §2 (PC):

```powershell
ssh -t -p 5822 ubuntu@10.20.11.14 "sudo pkill -f proxy_superadmin.py; sleep 1; sudo ss -ltnp | grep 8490 || echo libre"
```

**La autenticación de h1 o h2 falla o se queda en «Autenticando»:** buscar suplicantes sobrantes (comando de §0). Matar los sobrantes con `sudo pkill -f '^wpa_supplicant .*-i ens4'` en ese host (no toca al agente, cuyo comando empieza por `/usr/sbin/`) y reconectar una vez.

**Hay lista negra** (un equipo conecta pero no tiene tráfico). Las listas negras son flujos de prioridad 45000 y **no caducan mientras el equipo siga enviando tráfico**. Ver los de una MAC y borrarlos (borde, con `K` ya definida):

```bash
curl -s -u "onos:$K" http://192.168.201.2:8181/onos/v1/flows | python3 -c 'import sys,json; [print(f["deviceId"], f["id"]) for f in json.load(sys.stdin)["flows"] if f["priority"]==45000 and "FA:16:3E:71:08:66" in json.dumps(f).upper()]' | while read d i; do curl -s -u "onos:$K" -X DELETE "http://192.168.201.2:8181/onos/v1/flows/$d/$i" -o /dev/null -w "$d $i -> %{http_code}\n"; done
```

Cambiar la MAC del filtro (`FA:16:3E:71:08:66` es la de h2; la de h1 es `FA:16:3E:B6:96:08`). Esperado: `204`. Para borrar **todas** las listas negras, quitar la condición `and "…" in json.dumps(f).upper()` (cuidado: también quita las que ponga R5).

**Logs del mapper y de RADIUS** (en ctrl-2): ver §4.
