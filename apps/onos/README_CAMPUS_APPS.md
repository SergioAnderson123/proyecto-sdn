# Apps de ONOS propias (campus-dhcp, campus-meters, gateway-arp)

Portadas tal cual desde `topologia14-deploy` (código Java, tests JUnit y `.oar` ya compilado en `dist/`; cada una
trae su propio `README.md` con el diseño y las instrucciones de compilación/instalación). Esta sesión solo las
trajo al repo para que existan en `redesign/arch-v2` — **todavía no están activadas ni configuradas en
`infra/ctrl`**, a diferencia de `apps/onos/policy_mapper`, que sí se despliega con `infra/ctrl/up.sh`.

## Lo que falta para que funcionen de verdad aquí (no es trivial, pendiente)

- **`generar_config_dhcp.py`, `generar_config_meters.py`, `generar_config_gateway_arp.py`** (vivían en
  `R2/policy/` de `topologia14-deploy`, junto a un plan de topología `vnrt_topologia14.json`): generan la
  configuración REST que cada app necesita (rangos DHCP por subred, medidores por puerto, gateways ARP por
  switch) a partir del plan real de la slice. No se portaron todavía: sin ellos, instalar estas apps no sirve de
  nada (no tienen configuración). Es la misma tarea que `R1/deploy/topologia14` (86 archivos, playbooks
  `76_gateway_arp.yml`, `82_dhcp_app.yml`, `90_meters_app.yml`) — pendiente de portar y adaptar al layout
  `infra/`.
- **`campus-dhcp` reemplaza la app DHCP estándar de ONOS** (su propio README lo dice explícito: "Reemplaza a la
  app DHCP estándar (`org.onosproject.dhcp`), que debe quedar desactivada"). **Esto choca con lo que ya está
  desplegado:** `infra/ctrl/up.sh` activa y configura `org.onosproject.dhcp` (el DHCP incorporado de ONOS) como
  parte del arranque normal de un nodo de control, y el VNRT real lo usa hoy. Activar `campus-dhcp` sin
  desactivar antes el DHCP estándar deja los dos sirviendo al mismo rango. **No actives esta app contra
  ctrl-1/2/3 sin decidir primero (con el equipo) si se reemplaza el DHCP estándar o se quedan con el actual** —
  es justo el tipo de decisión que requiere acuerdo explícito, no algo para resolver solo en un commit.
- **`gateway-arp`**: su propio README dice "Aún no se ha instalado ni probado en el clúster" incluso en
  `topologia14-deploy` — nunca llegó a validarse en vivo, ni siquiera allá.
- **`campus-meters`**: no reemplaza nada existente (no hay medidores hoy en `infra/`), así que no tiene el
  conflicto de `campus-dhcp`; se puede activar cuando se le escriba su configuración (depende de
  `generar_config_meters.py`, pendiente también).

## Cómo compilar (en tu PC, con Docker; no hace falta tocar las VM)

Cada carpeta ya trae su `.oar` compilado en `dist/`, construido contra ONOS 2.7.0. Para recompilar tras un
cambio, ver el `README.md` de cada app (todas usan la imagen `maven:3.8.6-eclipse-temurin-11` y un volumen de
Docker para la caché de Maven).
