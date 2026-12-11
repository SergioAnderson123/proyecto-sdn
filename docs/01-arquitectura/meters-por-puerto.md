# Meters por puerto de acceso (app de ONOS `campus-meters`)

> **Portado de `topologia14-deploy`** (rutas adaptadas a esta rama; la app y su generador de configuración
> —`apps/onos/campus-meters`, `overlays/r2-policy/generar_config_meters.py`— ya estaban portados desde antes).
> La historia de depuración de abajo es la de la prueba original en el slice de 14 VM; se deja tal cual por su
> valor de diseño.

**Estado (17-nov-2026):** la app compila y pasa 7 pruebas Java; el generador de configuración 6 pruebas Python. **Probado en vivo:**
- OVS 3.3.9 acepta la regla con `meter + CONTROLLER` (`priority=40510,udp,in_port=1,tp_src=68,tp_dst=67 actions=meter:1,CONTROLLER`); la app crea el medidor y pone la regla 2 s después, cuando está ADDED (90).
- El medidor DHCP descarta de verdad: de 200 tramas inyectadas desde el host pasan **10** (la ráfaga) y se descartan **190**, en sw-acc-1 y en sw-acc-2 (91).
- El DHCP normal bajo medidor sigue funcionando (83 en sw-acc-1: ACK, IP en ONOS, regla /32, RELEASE); sus 3 paquetes se cuentan en el medidor sin descartes.
- EAPOL medido (20 pps, ráfaga 20): h1 y h2 reautenticaron con los medidores puestos; el medidor de EAPOL vio 8 tramas del handshake EAP-TLS y descartó 0.
- Reposición al reconectar: **modo suave** (quitar y volver a poner el controlador 12 s) OK; **modo real** (reiniciar Open vSwitch, que borra flujos y medidores): los medidores y las reglas volvieron en ~9 s (92).
**Hallazgo del modo real (corregido, por probar):** tras el reinicio las dos reglas quedaron atadas al **medidor 1** (el de DHCP, 10 pps) y el medidor 2 (20 pps, el de EAPOL) quedó ADDED sin uso, así que EAPOL se limitaba a 10 pps y compartía cuota con DHCP. El playbook daba OK porque solo comparaba cantidades. Ahora la app comprueba en cada ciclo que el medidor de cada regla tiene el rate y la ráfaga de su clase y que no lo comparte con otra clase; si no, adopta el medidor propio que sí corresponde (o rehace), retira la regla y la repone en el ciclo siguiente, y no retira un medidor que otra clase sigue usando. `files/pares_meters.py` (en el 90 y el 92) empareja cada regla con su medidor y marca `MAL` el estado cruzado. **Prueba con la corrección (18-nov):** tras el reinicio real, `emparejamiento=OK` (EAPOL 20/20 con el medidor 1 y DHCP 10/10 con el 2) y todo repuesto en ~10 s.
**Causa raíz del cruce (encontrada en esa misma prueba):** al reinstalar, ONOS conserva la configuración de la app, que arrancó con ella y 1 s después la republicó el playbook: la app **rehizo todo dos veces en un segundo**, pidiendo medidores con los mismos ids mientras ONOS aún daba de baja los anteriores. Quedaron los medidores en el switch pero **0 reglas** durante más de un minuto. Cuatro cambios: (1) una configuración igual a la aplicada no rehace nada; (2) tras retirar medidores se espera 6 s antes de pedir otros; (3) con un medidor propio en `PENDING_REMOVE` no se piden nuevos; (4) un medidor que lleva más de 30 s sin llegar a ADDED se rehace. **Prueba (18-nov, b587338):** la configuración repetida ya no rehace nada (una sola tanda) y el reinicio real de Open vSwitch dejó `emparejamiento=OK` en ~10 s. Pero en **sw-acc-1** tras reinstalar, ONOS dejó el medidor 1 (EAPOL) en `PENDING_ADD` aunque el switch lo tiene (`meter=1 rate=20`), y la app lo retiraba, ONOS reutilizaba el id 1 y se atascaba otra vez: sin regla de EAPOL en ese switch, en un lazo cada ~40 s. **Corrección:** un medidor atascado más de 30 s se **aparta en cuarentena** sin retirarlo (su id sigue ocupado en ONOS y el siguiente recibe otro id, que no choca con el del switch), solo se adoptan medidores en `ADDED`, y la cuarentena se vacía al rehacer el switch o desactivar la app. **Falta:** reinstalar con este `.oar` y ver las reglas de los dos switches.

**Interacción con R5 (18-nov, en vivo):** la prueba 91 (200 tramas DHCP seguidas desde h1) hizo que R5 **revocara la sesión de h1** ("revocada por R5; lista negra 300 s"): el espejo de R5 (prio 41000) copia al IDS antes de que el medidor (prio 40510) limite, así que el IDS ve la inundación completa. Es el comportamiento buscado de la cadena (medidor: protege al controlador; R5: detecta y castiga al emisor); tras 300 s hay que reautenticar al host (`72 -e arrancar=true`). **Pendiente observado:** ONOS muestra "4 total, 2 ADDED": los dos flujos de sw-acc-1 siguen `PENDING_ADD` aunque están en el switch con el mismo cookie que ONOS y contando paquetes; estado de ONOS, sin efecto sobre el tráfico; `92 -e modo=suave -e sw=sw-acc-1` lo **reconcilió**: ONOS pasó a "4 total, 4 ADDED" y el switch quedó con `emparejamiento=OK` (EAPOL 20/20 en el medidor 3, DHCP 10/10 en el 1) en ~35 s. Durante esos segundos la app retiró 3 veces seguidas un "medidor huérfano 2" que ONOS volvía a empujar al reconectar el switch, y terminó de converger sola; el estado `PENDING_ADD` de ONOS era un resto de la vida anterior de esos flujos.

## Para qué
Una inundación de EAPOL o de DHCP en un puerto de acceso llega hoy entera al controlador (los flujos de R1 y R2 mandan esos paquetes al controlador sin límite). Los medidores limitan eso **en el switch**, por puerto: lo que pasa del límite se descarta sin molestar al controlador ni a los demás puertos.

| Clase | Límite (diseño de R1) | Regla aditiva (tabla 0) | Prioridad |
|---|---|---|---|
| EAPOL (0x888E) | 20 pps, ráfaga 20 | `in_port=P, eth_type=0x888e` → medidor, `CONTROLLER` | 50010 (sobre la de sesión de R1, 50000) |
| DHCP del cliente (UDP 68 a 67) | 10 pps, ráfaga 10 | `in_port=P, udp 68→67` → medidor, `CONTROLLER` | 40510 (sobre el DHCP de R2, 40500; bajo el DROP externo 40600 y el espejo de R5 41000) |

Es **aditivo y reversible**: no toca el Policy Mapper ni las reglas existentes (las originales siguen debajo como respaldo). Las prioridades están en `overlays/prioridades.yaml` (`meter_dhcp_puerto`, `meter_eapol_puerto`).

## Por qué una app y no un playbook
En el REST de ONOS crear un medidor y una regla que lo usa funciona (84), pero **borrar un flujo no borra su medidor**, hay que crear el medidor antes que la regla y quitarla antes que el medidor, y ONOS no garantiza que un medidor siga en el switch tras reconectarlo. Eso es ciclo de vida, y lo lleva una app:
- **Lee los puertos de acceso del mismo plan** que el vigilante, el Gateway ARP y la app DHCP (`generar_config_meters.py`): un switch nuevo del plan queda cubierto con una línea.
- **Crea el medidor y espera a que esté ADDED en el switch antes de poner la regla** (lazo de 3 s).
- **Si un switch cae o vuelve, olvida todo lo suyo y lo rehace desde cero**; si un medidor desaparece del switch, lo recrea.
- **Al desactivarla retira reglas Y medidores** (también los huérfanos de una activación anterior).

## Escala
Lineal en puertos de acceso, no en usuarios: 2 medidores y 2 reglas por puerto (≈ 100 por switch de 48 puertos; ≈ 3 000 en 31 switches). `meter-features` de sw-acc-2 (OVS 3.3.9): `max_meter:200000`, así que la capacidad no limita.

## Cómo se usa
En esta rama, desde `deploy/vnrt/`:
```
PLAYBOOK=90_meters_app.yml ./lanzar.sh                                            # solo lee
PLAYBOOK=90_meters_app.yml ./lanzar.sh -e accion=instalar -e confirmar=true       # empieza por DHCP en sw-acc-2
PLAYBOOK=90_meters_app.yml ./lanzar.sh -e accion=instalar -e confirmar=true -e solo=acc-1,acc-2 -e clases=dhcp,eapol    # todos y las dos clases
PLAYBOOK=72_suplicante.yml ./lanzar.sh -e arrancar=true                           # con EAPOL: EAP-TLS debe seguir autenticando dentro de 20 pps
PLAYBOOK=90_meters_app.yml ./lanzar.sh -e accion=quitar -e confirmar=true         # retroceso
```
(Las pruebas numeradas 83/84/90/91/92 citadas arriba son del slice original de `topologia14-deploy`; en esta rama el equivalente de instalación/retroceso es el playbook 90 de arriba.)

## Riesgos que la prueba debe cerrar
- Que EAP-TLS (≈ 10 a 20 tramas seguidas) quepa en 20 pps con ráfaga 20: si no, subir la ráfaga con `--eapol 20/40` en `generar_config_meters.py` (un parámetro).
- Que ONOS cree el medidor en el switch con el driver actual (en el REST ya funcionó) y que la regla con `meter + CONTROLLER` sea aceptada por OVS.
- Que tras reconectar un switch la app rehaga todo (parar la NIC del switch un momento y mirar el log `Meters`).

## Fuera de esta versión
El DROP de respuestas DHCP desde puertos de acceso (servidor falso, UDP 67→68) va aparte (prio 40600). El medidor de MAB (fallback) se añade como una clase más cuando el fallback se despliegue (ver `services/r2-mab-vm`, de `marianajo3`).
