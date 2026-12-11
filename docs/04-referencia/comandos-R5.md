# Comandos de la exposición: R5 (seguridad perimetral)

Guion de comandos para la demostración en vivo de R5. Los nombres de la topología del plan de pruebas son: `host-jhon` = `vm-atacante`, `sw-edge` = `switch-borde`, `host-bob` = `h1-profesor` y `host-alice` = `h2-alumno`.

> Las claves no van en el repositorio. `R5_PASS` (clave del usuario `ubuntu`) y `ONOS_PASS` (clave del usuario `onos` de ONOS) se escriben en la terminal, nunca en un archivo.

## 1. Arrancar el War Room (en `switch-borde`)

Un comando por vez:

```bash
cd ~/proyecto-sdn-redesign
```

```bash
read -rsp 'Clave ubuntu: ' R5_PASS && export R5_PASS ONOS_PASS=<clave_ONOS>
```

Aquí `<clave_ONOS>` es un marcador: se escribe la clave real de ONOS **sin los signos `<` y `>`** (bash los lee como redirección y da `syntax error near unexpected token newline`). El comando pide la clave de `ubuntu` sin mostrarla al teclear.

```bash
python3 apps/warroom/server.py
```

Debe imprimir `War Room de R5 · modo REAL` y `Abre http://localhost:8800/`. Esa terminal queda ocupada mientras el War Room corre (`Ctrl+C` lo apaga).

## 2. Abrir el túnel (en la PC, en otra terminal)

El War Room solo escucha en el `localhost:8800` de `switch-borde`. **Después de arrancarlo**, el túnel se abre desde la PC, en una terminal aparte (no en `switch-borde`), y se deja abierta:

| Qué | Comando (PowerShell de la PC) | Dirección |
|---|---|---|
| War Room | `ssh -L 8800:127.0.0.1:8800 ubuntu@10.20.11.14` | http://localhost:8800 |
| Panel del Policy Mapper (roles) | `ssh -L 5000:192.168.201.2:5000 ubuntu@10.20.11.14` | http://localhost:5000/panel/ui/ |

- Cada túnel pide la clave de `ubuntu` y luego no hay que escribir nada: si se cierra esa terminal, la página deja de verse.
- Si el túnel estaba abierto de antes y la página no carga, cerrarlo y abrirlo otra vez.
- Si dice que el puerto 8800 ya está en uso, hay un túnel viejo activo: cerrarlo, o usar otro puerto local (`ssh -L 8801:127.0.0.1:8800 ...` y entrar por http://localhost:8801).

En el navegador, zoom del 120 al 130 %.

## 3. Comprobación previa (en `switch-borde`)

Verificación completa de R5 (ONOS, espejo, sensores, Policy Mapper):

```bash
python3 apps/ids/herramientas/verificar_r5.py
```

Esperado: 5/5 switches, espejo en el borde y los dos core, 26 reglas locales en cada sensor y 0 DROP activos. El aviso "0 READY de 1" de ONOS es cosmético.

Sesiones 802.1X activas (R1):

```bash
curl -s http://192.168.201.2:5000/sessions | python3 -m json.tool | grep -E "username|vlan|rol"
```

## 4. Los seis ataques de la demostración

Se lanzan desde el War Room (pestaña **Pruebas R5**, botón **LANZAR PRUEBA**). Entre una prueba y otra, **Recuperar laboratorio** y esperar el mensaje `sesión activa`.

| # | Prueba | Origen | Comando manual (desde `apps/ids/herramientas/pruebas_attacks/`) |
|---|---|---|---|
| 1 | UDP Flood | host-jhon | `sudo python3 udp_flood.py --destino 10.0.0.40 --puerto 8001 --count 200 --pps 100` |
| 2 | ICMP Flood | host-jhon | `sudo python3 icmp_flood.py --destino 10.0.0.10 --count 250 --pps 100` |
| 4 | TCP SYN Flood | host-jhon | `sudo python3 syn_flood.py --destino 10.0.0.40 --puerto 8001 --modo flood --count 250 --pps 100` |
| 5 | SSH Brute Force | host-jhon | `python3 ssh_brute_force.py --destino 10.0.0.10 --puerto 2222` |
| 8 | HTTP Exploit (SQLi) | host-jhon | `python3 http_exploit_attempts.py --destino 10.0.0.40 --puerto 8001 --modo sqli` |
| 14 | Lista negra de IPs | server | `ping -c 5 -W 1 203.0.113.60` |

El War Room copia los scripts a `/tmp/r5pruebas` de cada VM y los ejecuta ahí.

## 5. Qué mirar durante la demostración

En el War Room: la tabla **Drops activos** (IP, switch, prioridad 42000, tiempo de mitigación), la pestaña **Reglas de switches** y **Integrador en vivo**.

En `node-sec-1` o `node-sec-2`:

```bash
sudo docker exec r5-integrador r5ctl estado
```

```bash
sudo docker exec r5-integrador r5ctl bloqueos
```

```bash
sudo docker logs --since 10m r5-integrador 2>&1 | tail -25
```

DROP de R5 instalados en ONOS (desde `switch-borde`):

```bash
curl -s -u "onos:$ONOS_PASS" http://192.168.201.2:8181/onos/v1/flows | python3 -c "import sys,json; [print(f['deviceId'][-4:],'t',f['tableId'],'p',f['priority'],f['appId']) for f in json.load(sys.stdin)['flows'] if f['priority']==42000]"
```

## 6. Dejar el laboratorio limpio

Lo normal es el botón **Recuperar laboratorio** del War Room. A mano, en cada sensor:

```bash
sudo docker exec r5-integrador r5ctl desbloquear <ip>
```

## 7. Si algo falla

**El espejo no copia** (`r5ctl estado` muestra "NO instalado"). En cada sensor:

```bash
cd ~/proyecto-sdn/infra/ids && export TOPOLOGIA_ARCHIVO="$PWD/topologia.yaml" && sudo -E docker compose run --rm espejo
```

```bash
sudo ip link set ens4 promisc on; sudo ip link set ens5 promisc on
```

**El atacante externo no llega** (`host-jhon` / `vm-atacante`):

```bash
sudo ip neigh replace 203.0.113.254 lladdr 02:00:5e:00:00:fe dev ens4 nud permanent
```
