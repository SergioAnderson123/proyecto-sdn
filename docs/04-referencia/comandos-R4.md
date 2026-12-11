# Comandos de la exposición: R4 (DDoS desde dentro de la intranet)

Guion de comandos para la demostración en vivo de R4. Nombres de la topología del plan de pruebas: `host-bob` = `h1-profesor` (10.0.1.100) y `host-alice` = `h2-alumno` (10.0.2.100).

> `R5_PASS` (clave de `ubuntu`) se escribe en la terminal y no va en ningún archivo. `ONOS_PASS` es la clave por defecto de ONOS del laboratorio (`rocks`).

## 1. Túneles y War Room

Los mismos que en [comandos-R5.md](comandos-R5.md), secciones 1 y 2: primero el arranque de `apps/warroom/server.py` en `switch-borde` y después el túnel al puerto 8800 desde la PC, en otra terminal. La demostración de R4 se lanza desde la pestaña **Pruebas R4**.

## 2. Preparación: dejar a host-alice sana

R4 ataca desde `host-alice` (alumno02) hacia el servicio `10.0.0.40:8001`, que su rol permite. Antes de grabar o exponer, comprobar que tiene sesión y que llega al servicio.

Sesiones 802.1X (en `switch-borde`). Deben aparecer `alumno01` y `alumno02` con `vlan 20` y rol `Alumno`:

```bash
curl -s http://192.168.201.2:5000/sessions | python3 -m json.tool | grep -E "username|vlan|rol"
```

Acceso al servicio (en `host-alice`). Debe dar `200`:

```bash
curl -s -o /dev/null -m 3 -w "8001 %{http_code}\n" http://10.0.0.40:8001
```

Si alumno02 apareciera con otro rol (por ejemplo `Laboratorio`, tabla 11), el ataque no llega al servicio. Se corrige en el panel del Policy Mapper (`http://localhost:5000/panel/ui/`, sección **Equipos**) cambiándolo a `alumno`.

## 3. El ataque de la demostración: R4-1 SYN Flood interno

Desde el War Room: pestaña **Pruebas R4**, prueba **1 SYN Flood interno**, **LANZAR PRUEBA**. Resultado esperado: `CORRECTO: bloqueado 10.0.2.100 en N ms` con un DROP de prioridad 42000 en `sw-acc-2`.

Comando manual (en `host-alice`):

```bash
sudo timeout 5 hping3 -S -q -i u2500 -p 8001 10.0.0.40
```

Otras pruebas del plan, si se quieren mostrar:

| # | Prueba | Comando manual |
|---|---|---|
| 2 | HTTP GET Flood (host-alice) | `python3 ~/http_flood.py --destino 10.0.0.40 --puerto 8001 --modo get --pps 30` |
| 5 | DDoS desde dos equipos (host-bob y host-alice, a la vez) | `sudo timeout 10 hping3 -S -q -i u40000 -p 8001 10.0.0.40` |
| 7 | Tráfico normal (no debe bloquear) | `for i in $(seq 1 10); do curl -s -o /dev/null -m 5 -w "peticion $i: %{http_code}\n" http://10.0.0.40:8001/; sleep 1; done` |

## 4. Qué mostrar para explicar R4 a fondo

Tras el bloqueo hay dos capas: el DROP por IP y la revocación de la sesión.

- **Drops activos** (War Room): la IP `10.0.2.100` bloqueada en `sw-acc-2`, prioridad 42000.
- **Sesiones 802.1X** (War Room): alumno02 ya no tiene sesión.
- **Reglas de switches** (War Room): la regla de prioridad 45000 por MAC en `sw-acc-2`.

La misma comprobación por línea de comandos, desde `switch-borde`:

```bash
curl -s -u "onos:$ONOS_PASS" http://192.168.201.2:8181/onos/v1/flows | python3 -c "import sys,json; [print(f['deviceId'][-4:],'t',f['tableId'],'p',f['priority']) for f in json.load(sys.stdin)['flows'] if f['priority'] in (42000,45000)]"
```

Log del integrador (en `node-sec-1`), con la línea `BLOQUEO ...` y `I11: sesión ... revocada`:

```bash
sudo docker logs --since 5m r5-integrador 2>&1 | tail -15
```

## 5. Recuperar a host-alice después de cada prueba

R5 revoca su sesión y deja su MAC en lista negra 300 s. Lo normal es el botón **Recuperar laboratorio** y esperar el mensaje `h2-alumno: sesión activa`. Si no basta, a mano:

En `switch-borde`, quitar la regla por MAC (h2 = `fa:16:3e:71:08:66`, h1 = `fa:16:3e:b6:96:08`):

```bash
bash ~/desbloquear.sh fa:16:3e:71:08:66
```

En `host-alice`, volver a autenticar:

```bash
sudo wpa_cli -i ens4 -p /run/wpa_supplicant reauthenticate
```

Si el supplicant no está corriendo (tras un reinicio de la VM):

```bash
sudo wpa_supplicant -B -D wired -i ens4 -c ~/supp/wpa_alumno_02.conf -C /run/wpa_supplicant
```

Esperar unos 10 s y repetir la comprobación de la sección 2.
