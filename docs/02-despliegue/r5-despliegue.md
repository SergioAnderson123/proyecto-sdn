# Despliegue de R5 en el slice de 14 VM (dos sensores IDS)

Adaptado a la topología **v4** ([`docs/topologia-v4-14vms.drawio`](../../docs/topologia-v4-14vms.drawio)), que parte de la del informe previo del Lab 6 e incorpora los comentarios del profesor: control in-band, un solo uplink por acceso y sensores únicamente en los cores. La VM Controller (R1/R2) se despliega aparte: ver [`R1/deploy/`](../../R1/deploy/README.md) y [`docs/DESPLIEGUE_UBUNTU.md`](../../docs/DESPLIEGUE_UBUNTU.md).

## 1. Qué cambió respecto al slice anterior

| Antes (VNRT, 31/10) | Ahora (14 VM) | Cómo lo resuelve R5 |
|---|---|---|
| 1 Core, 1 IDS con 1 NIC de espejo | 2 cores (`sw-core-1`, `sw-core-2`) y 2 sensores (`nodo-sec-1`, `nodo-sec-2`) | `topologia.yaml` describe cores, puertos y NIC; cada sensor captura en una NIC por core |
| 1 ONOS, 1 Policy Mapper | Clúster ONOS de 3 nodos; Policy Mapper primario y réplica | El integrador, `espejo.py` y `r5ctl` prueban los nodos en orden y siguen con el siguiente si uno cae |
| DROP externo en un Core | Con ECMP el tráfico del atacante entra por cualquiera de los dos cores | El DROP se instala en **ambos** cores con una sola petición |
| Espejo por `ipv4_dst`/`ipv4_src` en el Core | Un paquete puede cruzar los dos cores | Espejo al **ingresar** (por puerto de entrada), sin copiar la troncal entre cores: una copia por paquete |
| Atacante = alias IP en h4 | `vm-atacante` real detrás del gateway NAT | `redes.externa` en `topologia.yaml` |
| `PUERTO_IDS`, `PUERTO_UPLINK`, `IDS_MAC`, `CORE_DEVICE` en el `.env` | Varios switches, puertos y MAC | Van en `topologia.yaml`, por **nombre de interfaz** (el número de puerto se resuelve contra ONOS) |
| Red de gestión y control **fuera de banda** (192.168.100.0/24 en todas las VM) | Control **in-band**: un segmento multipunto une los 3 ONOS con `sw-core-1` y `sw-core-2`; los accesos llegan a ONOS por su uplink al core | La subred va en `redes.control` y entra sola a la lista blanca: un DROP de R5 nunca corta el canal OpenFlow |
| Cada acceso con 2 uplinks (casi full-mesh con los cores) | Un uplink por acceso: `sw-acc1` al core-1, `sw-acc2` al core-2 (árbol jerárquico, sin lazos L2 entre accesos y cores) | `entradas` de cada core: gateway, servidores y **su** acceso |
| Espejo también en los accesos (este-oeste) y SPAN cruzado entre accesos | **Sin SPAN ni sensor en los accesos**: un IDS por acceso no escala (20 accesos = 20 IDS) | El espejo vive solo en los cores (sección 4) |

El laboratorio de Docker y el modo de un solo Core siguen funcionando sin cambios: si no se define `TOPOLOGIA`, `espejo.py`, el integrador y `r5ctl` usan las variables de entorno de siempre.

## 2. Qué corre en cada VM

| VM | Qué | Carpeta |
|---|---|---|
| `nodo-ctrl-1`, `-2`, `-3` | ONOS (clúster) y servicios de R1/R2; monitoreo en el nodo 3 | `R1/deploy/` |
| `sw-core-1`, `sw-core-2` | Open vSwitch. **Aquí se instala el espejo** de R5 y el DROP de atacantes externos | (ONOS por REST) |
| `sw-acc1`, `sw-acc2` | Open vSwitch con sesiones de R1/R2. **Aquí se instala el DROP de hosts internos** (nunca el espejo, ver 4) | (ONOS por REST) |
| `nodo-sec-1`, `nodo-sec-2` | Suricata + integrador M09 + `r5ctl`; reciben el mismo espejo | `infra/ids/` |
| `vm-atacante` | Origen de los ataques externos | `R5/pruebas/` |

Cada sensor tiene `ens3` (gestión in-band, a un puerto de datos de su core) y **una NIC de espejo por core** (espejo cruzado: cada sensor ve ambos cores). No hay NIC de espejo hacia los accesos.

```
 vm-atacante -- gateway (NAT solo de salida) --+-- sw-core-1 ==LAG== sw-core-2 --+-- servidores
                                               |      |  \                /  |
                                               |      |   espejo cruzado   |
                                               |      |   nodo-sec-1/2     |
                                            sw-acc1   |                  sw-acc2
                                          (un uplink) |                (un uplink)
                                          h1, netns   |                h2, netns
 Clúster ONOS (nodo-ctrl-1/2/3) == segmento de control in-band (multipunto) == sw-core-1 y sw-core-2
```

## 3. Decisiones de diseño

1. **Espejo al ingresar.** Por cada core, por cada puerto de `entradas` (gateway, servidores y el acceso que cuelga de ese core) y por cada prefijo (`redes.home` y `redes.externa`), una regla `in_port + ipv4_src` a prioridad 41000 que reenvía con `NORMAL` y copia a los dos sensores. Como cada paquete entra a la red por un solo puerto de entrada, se copia una sola vez aunque ECMP lo reparta; un paquete que cruce los dos cores entra al segundo por la troncal (LAG), que no está en `entradas`. Por eso el espejo es **selectivo por subred**: solo IPv4 de las redes declaradas.
2. **Los dos sensores ven todo.** Cada sensor recibe la copia de ambos cores, así que cada uno ve ambos sentidos de un flujo aunque ECMP los reparta, y si uno cae el otro mantiene la cobertura. A cambio, cada alerta se detecta dos veces y los dos integradores piden el mismo DROP: ONOS lo trata como una sola regla (mismo `appId`, switch, selector y prioridad), que solo se refresca.
3. **MAC por NIC.** La red virtual solo entrega a una VM las tramas dirigidas a la MAC de la NIC. El espejo reescribe `eth_dst` de cada copia con la MAC de la NIC del sensor que le toca (`mac` en `topologia.yaml`); el reenvío normal sale primero y con la MAC original.
4. **DROP.** Atacante externo: en **todos** los cores. Host interno: en el acceso donde ONOS lo ubica (`GET /hosts`), y además se pide al Policy Mapper (primario o réplica) revocar su sesión. Prioridad 42000: gana a la sesión de R2 (40001) y queda bajo el DROP temporal de R1 (45000). Mapa completo: [`prioridades.yaml`](prioridades.yaml).
5. **Clúster.** `ONOS_URL` y `MAPPER_URL` admiten varios nodos: se usa el primero que responda y se recuerda cuál fue. Un 4xx no cambia de nodo (es una respuesta válida de ONOS); un fallo de red o un 5xx sí.
6. **NIC del sensor.** `up.sh` las deja en modo promiscuo, sin IPv6 y sin GRO/LRO, para que el sensor no transmita nada hacia los cores y Suricata no vea paquetes unidos que no existieron.
7. **Control in-band.** ONOS (y el Policy Mapper) están en el segmento de control, alcanzable por los switches a través de los cores. Tres consecuencias: (a) `redes.control` se agrega a la lista blanca del integrador, porque un DROP que alcanzara a un controlador cortaría el canal OpenFlow de los switches; (b) el segmento no forma parte de `HOME_NET` ni se espeja (Raft y OpenFlow no deben generar alertas en Suricata); (c) los sensores llegan a ONOS por su `ens3`, conectado a un puerto de datos de su core (`entradas` no lo incluye).

## 4. Decisión tomada: sin espejo en los accesos

El informe previo preveía espejo también en los accesos. El profesor lo descartó, con dos argumentos que además coinciden con lo técnico:

- **No escala.** Un sensor por conexión con un acceso significa 20 IDS si hay 20 accesos; un SPAN cruzado entre accesos es inviable en un campus. Los sensores van donde se agrega el tráfico: en los **cores**.
- **Chocaría con R2.** El espejo de R5 reenvía con `NORMAL` a prioridad 41000, mayor que el flujo de sesión de R2 (40001). En un acceso, esa regla capturaría el paquete antes que las tablas de rol y **se saltaría la política de R2**.

Cobertura resultante: todo el tráfico entre VM distintas y con los servidores cruza un core y se ve allí. **No se ve** (a) lo que R2 descarta en el acceso antes de llegar al core ni (b) el tráfico local de un acceso (por ejemplo, entre h1 y sus netns). Queda declarado como limitación del piloto.

## 5. Archivos

| Archivo | Para qué | ¿Se versiona? |
|---|---|---|
| [`topologia.example.yaml`](topologia.example.yaml) | Plantilla: nodos ONOS y Policy Mapper, redes, cores (deviceId, `entradas`, puerto y MAC de espejo por sensor) | Sí |
| `topologia.yaml` | La del slice real (se copia de la plantilla) | **No** (los deviceId y las MAC cambian en cada slice) |
| [`.env.example`](.env.example) → `.env` | Ajustes de **este** sensor: `SENSOR`, `IDS_IFACES`, credenciales de ONOS | `.env` no |
| [`ids/up.sh`](ids/up.sh) | Valida la topología, prepara las NIC, levanta Suricata e integrador e instala el espejo | Sí |
| [`ids/macs.sh`](ids/macs.sh) | Lista las NIC del sensor con su MAC (antes de llenar `topologia.yaml`) | Sí |

## 6. Puesta en marcha

Requisitos: los tres nodos ONOS arriba, los cuatro switches y el gateway conectados (`python3 R1/deploy/slice.py estado`), Docker en los sensores y el repo clonado en cada uno.

**6.1 Datos del slice (una vez, desde cualquier sensor).** Con `.env` y una `topologia.yaml` provisional:

```bash
cd ~/proyecto-sdn/R5/deploy
cp .env.example .env && nano .env                    # SENSOR=nodo-sec-1 (o -2), IDS_IFACES, ONOS_USER/PASS
cp topologia.example.yaml topologia.yaml && nano topologia.yaml
```

Lo que hay que rellenar y de dónde sale:

| Dato | Cómo se obtiene |
|---|---|
| IP de los nodos ONOS y Policy Mapper | Segmento de control in-band `192.168.100.0/24` (`redes.control`) |
| `device` y nombres de interfaz de cada core | `sudo apt-get install -y python3-requests && ONOS_URL=http://<IP-ONOS>:8181/onos/v1 ONOS_PASS=rocks python3 ../lab/espejo.py --descubrir` (lista cada switch con `puerto N  nombre`). Si ONOS no entrega nombres de puerto, se pueden escribir los **números** en `topologia.yaml` |
| `entradas` | Interfaces del core hacia gateway, servidores y **su** acceso (`sw-acc1` en el core-1, `sw-acc2` en el core-2). **No** la troncal entre cores, el segmento de control, las de espejo ni la de gestión del sensor |
| MAC de cada NIC del sensor | `bash ids/macs.sh` en `nodo-sec-1` y en `nodo-sec-2` |
| Qué NIC del sensor está cableada a qué core | Ver **Identificar los enlaces** |

**Identificar los enlaces** (si el diseño del slice no lo dice). En el core, saca una trama por la interfaz de espejo y mira en qué NIC del sensor aparece:

```bash
# en sw-core-1, por cada interfaz de espejo (p. ej. ens11)
sudo arping -c 3 -I ens11 -s 192.0.2.1 192.0.2.2
# en nodo-sec-1 y nodo-sec-2
sudo tcpdump -ni ens4 -c 3 arp          # repetir con cada NIC de espejo: la que ve el ARP es la del otro extremo
```

**6.2 Validar y levantar** (en **cada** sensor, con su propio `.env`):

```bash
python3 ../codigo/topologia.py topologia.yaml        # OK: 2 core(s), 2 sensor(es), 3 nodo(s) ONOS ...
cd ids && chmod +x up.sh macs.sh && ./up.sh
```

`up.sh` imprime la MAC de cada NIC (deben coincidir con `topologia.yaml`), levanta Suricata e integrador, instala el espejo en los dos cores y muestra `r5ctl estado`. Instalar el espejo desde los dos sensores es inocuo: ONOS reemplaza reglas idénticas.

**6.3 Comprobar**

```bash
docker compose exec integrador r5ctl estado
#   Espejo al IDS (reglas / paquetes copiados por core):
#     sw-core-1: 8 reglas, N paquetes ...      <- N debe crecer con el tráfico
#     sw-core-2: 8 reglas, N paquetes ...
sudo tcpdump -ni ens4 -c 5 'ip'                      # en cada sensor, en cada NIC de espejo: debe verse tráfico IP
docker logs r5-suricata 2>&1 | tail                  # "af-packet en: ens4, ens5" y sin errores de captura
```

Con el espejo contando y `tcpdump` sin tráfico, la red virtual está descartando las copias: revisa que `mac` sea la de la NIC del sensor (no la de otra). Con `tcpdump` viendo tráfico y Suricata sin alertas, revisa `HOME_NET`, que sale de `redes.home`.

**6.4 Probar desde `vm-atacante`** (escenarios de `R5/lab/docker/attacks.py` adaptados, ver `R5/pruebas/`):

```bash
nmap -sS -p 1-1000 --max-rate 100 10.0.0.40         # debe bloquearse: r5ctl bloqueos muestra el DROP en sw-core-1 Y sw-core-2
docker compose exec integrador r5ctl bloqueos
docker compose exec integrador r5ctl desbloquear 203.0.113.10
```

## 7. Operación

```bash
docker compose exec integrador r5ctl estado|bloqueos|alertas -n 20|bloquear IP|desbloquear IP
docker compose run --rm espejo python3 /opt/r5/lab/espejo.py --quitar     # retira solo las reglas de espejo
docker compose down                                                       # apaga este sensor (el otro sigue)
```

`r5ctl bloquear IP` bloquea en ambos cores por defecto (`--dispositivo` para uno solo).

## 7.1 Monitoreo (Prometheus + Grafana, opcional)

No es parte de R5 en sí (si está apagado, el bloqueo sigue funcionando igual): expone en un tablero lo que ya hacen `r5ctl estado`
y `r5ctl alertas`, sin tener que entrar por SSH a cada sensor. Solo LEE: ONOS por REST, `eve-alerts.json` y `state.json` del
integrador; no instala ni borra flujos.

**En cada sensor** (`nodo-sec-1` y `nodo-sec-2`), junto al resto de R5:

```bash
cd ids && docker compose --profile monitoring up -d exporter    # puerto 9108
```

**En un nodo central** (`node-ctrl-2`; se eligió por tener el disco menos usado de los tres `node-ctrl-*` en la medición del
23/11 — `node-ctrl-3` ya acumula varias réplicas de prueba del `mapper-ha` de R2. El informe previo del Lab 6 lo había anotado
para `node-ctrl-3`: si se prefiere mantener esa VM, el único cambio es correr este `compose.yml` ahí en vez de en `ctrl-2`,
nada del código cambia):

```bash
cd infra/monitoring && docker compose up -d
#   Grafana:    http://192.168.201.2:3000   (admin/admin; también entra como anónimo, solo lectura)
#   Prometheus: http://192.168.201.2:9090
```

`infra/monitoring/prometheus.yml` apunta por defecto a `192.168.201.31:9108` y `192.168.201.32:9108` (`node-sec-1/2` en
`topologia.slice14.yaml`); si cambian las IPs de los sensores en otro slice, ajustar ahí. El tablero (`r5-perimetral.json`) es
el mismo del laboratorio de Docker ([`R5/lab/docker/monitoring/`](../lab/docker/monitoring/)), con una etiqueta `sensor` nueva en
cada métrica para distinguir `nodo-sec-1` de `nodo-sec-2` en los paneles.

No confundir con la "red de monitoreo" de `docs/PLAN_DIRECCIONAMIENTO.md` y `docs/DISENO_FASE_E.md`: ese término es la red del
**espejo** hacia los sensores (los puertos `core-1/1`, `core-2/1`, `borde/4-5`), no tiene nada que ver con este Grafana.

## 8. Lo que asume y lo que falta validar

Todo esto se probó con **pruebas unitarias y `docker compose config`**; **no se ha ejecutado en las VM del slice**:

- **Nombres de puerto.** Se asume que ONOS entrega `portName` en las anotaciones de cada puerto (`GET /devices/{id}/ports`). Si no, usar números en `topologia.yaml`.
- **Reenvío de los cores con `NORMAL`.** El espejo reenvía con `NORMAL`, igual que R2 en sus puertos de confianza. Con un uplink por acceso ya no hay lazos entre accesos y cores; el lazo posible es **el LAG entre cores más el segmento de control** si este es un medio compartido que une a ambos cores. Hay que comprobar en VNRT qué tipo de enlace entrega el slice y, si hace falta, mantener el segmento en un puerto/VLAN que los cores no reenvíen hacia el resto.
- **IPv6 en las interfaces.** Por indicación del JP, **todas** las interfaces de todas las VM llevan en netplan `dhcp6: false`, `accept-ra: false` y `link-local: []` (receta en [`docs/DESPLIEGUE_UBUNTU.md`](../../docs/DESPLIEGUE_UBUNTU.md) §0). Reduce el ruido IPv6 si hubiera un lazo, pero no lo elimina.
- **Arranque del control in-band.** Los switches de acceso deben alcanzar a ONOS a través de los cores **antes** de tener flujos instalados (modo `in-band` de OVS con IP en el puente, o un flujo base que ONOS no pise). R2 y R5 deben dejar pasar el segmento de control (y 6653/8181 solo hacia los switches), y los hosts de `10.0.0.0/24` no deben alcanzar a los controladores. **No se ha probado.**
- **`ens3` del slice.** En VNRT cada VM sigue teniendo la NIC de administración del slice (SSH); es acceso del slice, **no** canal de control, y el informe debe decirlo así.
- **Acceso aislado si cae su core.** Con un solo uplink, la caída de `sw-core-1` deja sin red a `sw-acc1`. Es la limitación aceptada del árbol; en un campus real se resolvería con MLAG o STP. El escenario 10 (caída de un core) se redefine: afecta al acceso que cuelga de él.
- **Red externa.** El informe previo no define la subred entre `vm-atacante` y el gateway. Se **propone** `203.0.113.0/24` (rango de documentación) en `redes.externa`; el gateway debe enrutar sin NAT hacia dentro (solo enmascara la salida del campus), para que los cores vean la IP real del atacante.
- **Servidor DHCP.** `10.0.0.250` (app DHCP de ONOS, R1/R2) está en la lista blanca; si el slice usa otra IP, cambiarla en `redes.lista_blanca`.
- **Recursos.** El informe previo prevé 2 vCPU y 4 GB por sensor con las reglas locales, y 4 vCPU y 8 GB con ET Open (`SURICATA_ET=1`). Con dos copias del tráfico de ambos cores, cada sensor recibe todo el tráfico espejado: medir CPU de Suricata y de los cores bajo ataque.
- **Los dos sensores ven lo mismo,** así que un ataque genera alertas y DROP duplicados. Es inocuo en ONOS, pero `r5ctl alertas` mostrará cada alerta dos veces si se mezclan los `eve-alerts.json`.
- **Mediciones.** Las del 31/10 (VNRT, un Core, un IDS) no son comparables con las de este slice: hay que repetirlas.

## 9. Convivencia con R1 y R2

El espejo se instala **solo en los cores**: un switch con sesiones de R2 (los accesos) lo saltaría (ver 4). Prioridades: espejo 41000, DROP de R5 42000, DROP temporal de R1 45000, sesión de R2 40001. `tests/test_prioridades.py` verifica este mapa contra el código. Cuando R5 bloquea a un host interno, el integrador pide al Policy Mapper `POST /sessions/revoke` (`MAPPER_URL`) para revocar también su sesión.

## Medición de los criterios cuantitativos pendientes

Tres criterios del proyecto tenían medida incompleta: tasa de falsos positivos (por alertas), escalabilidad de eventos y consumo de recursos (CPU, memoria y ancho de banda del espejo). Se miden con `medicion_r5.py`, que se ejecuta en **switch-borde** igual que `repeticiones.py` (pide la contraseña de `ubuntu` una vez y necesita `sshpass`). En `vm-atacante` hacen falta `scapy` y `hping3`.

```bash
python3 apps/ids/herramientas/medicion_r5.py fp --dry-run                       # muestra lo que haría, sin tocar ninguna VM (úsalo primero)
python3 apps/ids/herramientas/medicion_r5.py fp -n 5 --duracion 120 --nat 3     # falsos positivos: 5 corridas de tráfico mixto + 3 ráfagas de 40 usuarios tras un NAT
python3 apps/ids/herramientas/medicion_r5.py escala --origenes 10,25,50,100 -n 3
python3 apps/ids/herramientas/medicion_r5.py recursos --fase-s 60 --ifaces ens4  # reposo, espejo, DDoS y tráfico mixto; IDS_IFACES de infra/ids/.env
```

| Criterio | Qué mide | Cómo se calcula |
|---|---|---|
| Tasa de falsos positivos (%) | Alertas de Suricata sobre tráfico legítimo / alertas generadas | `fp`: cada alerta se atribuye a su atacante (el origen, o el destino si la firma salta sobre la respuesta); verdadera si es la IP maliciosa, falsa si es la IP del tráfico legítimo, «otra» si no es ninguna. Da la tasa estricta y la conservadora (con las «otras») |
| Escalabilidad de eventos | Orígenes maliciosos simultáneos que se bloquean sin degradarse | `escala`: para cada K, bloqueadas/K, tiempo hasta el último bloqueo, bloqueos por segundo y mitigación p50/p95/máx |
| Consumo de recursos | CPU y RAM de Suricata y del integrador, y Mbit/s y paquetes/s que llegan por las NIC de espejo | `recursos`: ejecuta `medir_recursos.py` en cada sensor (lee `/proc` y `/sys`, no necesita Docker) en las fases reposo, espejo, ddos y mixto |

Los orígenes falsos de `escala` y `recursos` son IPs de `203.0.113.104` en adelante (hasta 150): deben estar en el rango externo que el espejo copia al IDS (`203.0.113.0/24`), porque de otro rango Suricata no vería nada. Se desbloquean antes de cada corrida y sus bloqueos caducan solos a los 300 s.

Para no escribir la contraseña de ubuntu en cada ejecución (`repeticiones.py`, `verificar_r5.py` y `medicion_r5.py`): `echo -n LA_CLAVE > ~/.r5_pass && chmod 600 ~/.r5_pass`, o `export R5_PASS=LA_CLAVE` en la sesión. Ese archivo vive en el home, fuera del repositorio; no la subas a git. Los resultados quedan en CSV en el home del usuario (`~/r5_fp_*.csv`, `~/r5_escala_*.csv`, `/tmp/r5med/*.csv` en cada sensor). La lógica de cálculo está en `medicion_lib.py` y se prueba en `tests/test_medicion.py`.
