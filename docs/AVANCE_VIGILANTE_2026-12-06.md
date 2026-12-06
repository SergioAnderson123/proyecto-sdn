# Avance 2026-12-06: se retoma `vigilante.py` (reenvío proactivo) para R2

Contexto: Daniel pidió por WhatsApp volver a levantar `vigilante.py` (su diseño de reenvío proactivo, de
`proyecto-sdn-t14`) porque el panel de accesos depende de él y porque el actual `OUTPUT NORMAL` de
`redesign/arch-v2` es lo que causó la tormenta de broadcast de la sesión anterior. Pidió leer bien la
documentación vieja y levantarlo "como estaba antes".

## Qué se hizo hoy

### 1. Decisión: portar, no reescribir desde cero
Se comparó `redesign/arch-v2` (NORMAL/flood, lo que teníamos) contra `proyecto-sdn-t14` (árbol de expansión +
vigilante que recalcula ante caídas). Se confirmó que es **el mismo slice VNRT físico**: los 5 deviceId de
`plan_arboles.py` de t14 son idénticos a los de nuestro `policy.local.yaml` (sw-core-1/2, sw-acc-1/2,
switch-borde). Por eso se portó el módulo completo tal cual, sin adaptar ningún deviceId, en vez de reescribirlo
contra la topología de redesign (que de todos modos es la misma red).

**Por qué no seguir con NORMAL parchado:** ya tuvimos una tormenta real activando confianza en ambos uplinks de
cada acceso. El diseño de t14 (`docs/DISENO_FASE_E.md` en ese repo) ataca la causa de raíz: reemplaza `NORMAL`
por flujos unicast calculados sobre un árbol de expansión de la topología viva (tabla 60), que por construcción
nunca inunda y nunca puede formar un lazo.

### 2. Código portado (commits `684b42b` y `d5bc317` en `redesign/arch-v2`, ya pusheados)
- `policy_tables.py`: nueva bandera `reenvio: normal|proactivo` en `policy.yaml`/`policy.local.yaml` (default
  `normal`: nada cambia sin activarla). En `proactivo`, confianza/tablas de rol/cuarentena/portal usan
  `goto_table:60` en vez de `OUTPUT NORMAL`.
- Portados de t14 sin cambios: `caminos.py`, `flujos_proactivos.py`, `plan_arboles.py`, `puertos.py`, `capa3.py`,
  `recalculo.py`, `hosts_fijos.py`, `onos_multi.py`, `instalar_proactivo.py`, `vista_previa.py`, `estado.py`,
  `vigilante.py`, más `tasas_puertos.py` (mide pps por puerto, para detectar una tormenta antes de que crezca) y
  sus fixtures (`links.json`, `planes/vnrt_topologia14.json`).
- 211 tests portados/adaptados (uno dependía de `R5/deploy/prioridades.yaml`, que no existe en este repo; se
  reescribió contra las constantes reales de `policy_tables.py` de aquí). **468/468 tests pasan.**
- **Fix encontrado y corregido hoy, no estaba en el diseño original de t14 aplicado aquí:** `flujos_confianza`
  casa por VLAN sin filtrar por ethertype a prioridad 40001, así que en un puerto de confianza se traga el
  LLDP/BDDP antes de llegar al catch-all de R1 (40000). Confirmado en vivo: con los 5 switches conectados,
  `GET /onos/v1/topology` decía `clusters:5` (cada switch su propia isla) en vez de ver la red completa. Se
  agregó `flujos_lldp()`: LLDP (0x88cc) y BDDP (0x8942) al controlador a prioridad 40100, sobre la confianza, en
  todo switch. Documentado en el propio diseño de t14 (`DISENO_FASE_E.md §3.3`, "capa de refuerzo") pero nunca
  se había aplicado en `redesign/arch-v2` porque con `NORMAL` no hacía falta (OVS conmuta localmente sin
  necesitar que ONOS vea el enlace). El vigilante en modo proactivo sí lo necesita.

### 3. Desplegado en vivo en `ctrl-2` (con OK explícito en el chat en cada paso)
- `policy.local.yaml`: ya se había corregido en la sesión anterior (un solo uplink de confianza por switch de
  acceso, no los dos — eso fue lo que causó la tormenta). Sigue así.
- `policy_mapper` reiniciado con el código nuevo y forzado un `/policy/sync` completo. Confirmado en los 5
  switches: las reglas de LLDP (prioridad 40100) ya están instaladas.
- **Resultado medido:** `GET /onos/v1/links` ahora devuelve los 14 enlaces dirigidos esperados, todos `ACTIVE`,
  formando un solo grafo conexo entre los 5 switches. (El campo `clusters` de `GET /onos/v1/topology` sigue
  mostrando 5 — es un resumen cacheado de ONOS que no se recalculó; no importa, porque el vigilante lee
  `/links` directamente, no ese resumen.)
- No se tocó LDAP, RADIUS ni ninguna cuenta en ningún momento de hoy.

### 4. Hallazgo importante: Daniel ya había desplegado esto antes
En `/opt/vigilante` y `/etc/vigilante` de `ctrl-2` ya existía un despliegue completo (archivos del 16 al 24 de
noviembre, de `root`): el vigilante corrió como **respaldo** contra el clúster viejo de 3 nodos
(`192.168.201.1/2/3`), con `--aplicar` activo, del 16 nov 02:47 al 16 nov 21:39, cuando lo pararon. El servicio
systemd (`vigilante.service`) sigue instalado pero **deshabilitado e inactivo**; no se tocó hoy.

Ya existe `acceso.json` generado con la red completa (puertos de usuario: acc-1/acc-2 puerto 1, cores puerto 5 —
coincide con el diseño documentado) y `hosts_fijos.json` con las MAC reales del servidor. Son reusables tal
cual: no hace falta regenerarlos.

También existe `plan_capa3.json`: Daniel había avanzado hasta el modo capa 3 (subredes por switch de acceso,
`10.0.1.0/24` para acc-1, etc.), no solo el modo L2 básico. Pendiente de decidir si se retoma ese alcance o se
empieza por L2 nomás.

## Dónde queda la red ahora (fin del día)
- `reenvio` sigue en `normal`: el comportamiento para los usuarios no cambió nada hoy.
- ONOS ve la topología completa (14 enlaces, conexa) — esto es una mejora real incluso sin activar el vigilante.
- El vigilante sigue **detenido**, tal como lo dejó el equipo el 16 de noviembre. No se activó nada de reenvío
  proactivo todavía.
- Todo el código está commiteado y pusheado a `redesign/arch-v2` (`d5bc317`, HEAD).

## Para la próxima sesión
1. Actualizar los archivos en `/opt/vigilante` de `ctrl-2` con la versión portada hoy (tiene el fix de LLDP y usa
   `TABLA_PROACTIVA=60` consistente con el `policy_tables.py` ya desplegado).
2. Editar `/etc/systemd/system/vigilante.service`: quitar `--respaldo-de` (ya no hay clúster de 3 nodos; esta
   instancia es la única, actúa como principal) y apuntar `--onos` solo a `http://localhost:8181`.
3. Arrancar el servicio **sin `--aplicar`** primero (modo solo-avisa) y revisar el log / `GET :8099/estado`
   antes de dejarlo tocar flujos.
4. Decidir con el equipo (Daniel incluido) si se retoma el modo capa 3 (`plan_capa3.json` ya existe) o se
   empieza solo con el modo L2 (`reenvio: proactivo` sin `--subredes`) y se escala después.
5. Activar `reenvio: proactivo` por etapas, con `tasas_puertos.py` como freno en cada paso (igual que el orden
   original de t14): núcleo/borde primero (sin usuarios) → `sw-acc-1` con una prueba real → `sw-acc-2` → global.
6. Volver a probar el escenario original pedido: `alumno01` llega a `virtual_library` pero no a `grade_system`.
