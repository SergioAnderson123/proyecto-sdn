# playground

Código y pruebas de los milestones R1/R2/R5 (ya eliminados del repo) que no forman parte del despliegue real en
`infra/`/`apps/`/`overlays/`, pero que siguen teniendo una prueba que vale la pena conservar. No se corren junto
al resto de la suite (`apps/.../tests`, `overlays/.../tests`, `tests/test_prioridades.py`) ni se mantienen al
mismo nivel: si algo rompe aquí no bloquea el despliegue.

- `agente_802_1x/` — agente 802.1X de los hosts (`agente.py`); usa los fixtures de `supplicants/`. Ya promovido y
  mantenido de verdad en `apps/agente_802_1x/`; esta copia es solo el fixture original de referencia.
- `mab_vm/` — MAC Authentication Bypass de respaldo (`mab_vm.py`).
- `portal_cautivo/` — servidor HTTP(S) del portal cautivo de R2 (`server.py`) y `portal_auth` (ahora en
  `overlays/r2-policy`). Ya promovido y mantenido de verdad en `apps/portal_cautivo/`; esta copia es solo el
  fixture original de referencia.
- `supplicants/` — certificados y `.conf` de `wpa_supplicant` de prueba (los regenera
  `apps/radius/raddb/certs/regenerar.sh`); los usa `agente_802_1x/`.

(`slice/`, el asistente de despliegue por Ansible de la VNRT, se borró: estaba roto —diez de sus pruebas fallaban
por rutas de `R1/deploy` y `R2/policy` que ya no existen en esta rama— y lo reemplaza por completo `deploy/vnrt/`
+ `lanzar.sh`, el despliegue por Ansible real de esta rama.)

Ejecutar todo:  `python -m pytest tests/playground -q`
