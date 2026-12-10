# Inspección de las VM del slice (solo lectura)

Responde: qué corre en cada una de las 14 VM, de qué rama salió cada archivo, qué falta y qué sobra, y cómo están R1, R2,
R4, R5 y el fallback MAB. **No modifica ni borra nada** en las VM.

| Archivo | Dónde corre | Qué hace |
|---|---|---|
| `inspeccionar.sh` | switch-borde | entra a cada VM por SSH, consulta ONOS y el Policy Mapper, deja `salida-<fecha>.tar.gz` |
| `sonda.sh` | dentro de cada VM (la envía el anterior) | recoge clones, contenedores, servicios, procesos, puertos, archivos y comprobaciones del rol |
| `analizar.py` | tu PC, en el repo | compara con `integracion/t14-arch-v2`, `redesign/arch-v2` y `topologia14-deploy`, escribe `informe.md` |

## Uso (PowerShell, desde la raíz del repo)

```powershell
scp -r deploy/vnrt/inspeccion ubuntu@10.20.11.14:
```

```powershell
ssh -t ubuntu@10.20.11.14 "bash inspeccion/inspeccionar.sh"
```

```powershell
scp "ubuntu@10.20.11.14:inspeccion/salida-*.tar.gz" .
```

```powershell
git fetch --all
```

```powershell
python deploy/vnrt/inspeccion/analizar.py (Get-ChildItem salida-*.tar.gz | Select-Object -Last 1).Name
```

`--matriz` (en `inspeccionar.sh`) prueba además desde h1 y h2 el acceso a los 9 servicios. Genera tráfico: con reglas
viejas de *port scan* en los sensores, R5 podría bloquear al host.

El informe y el `.tar.gz` contienen MAC, usuarios y configuración de la red (las claves se ocultan): no subirlos al repo.

## Antes de borrar nada

- `tests/` **no es todo prueba**: `deploy/hosts/hosts.yml` saca de `tests/playground/supplicants` los certificados y los
  `wpa_*.conf` de los hosts.
- Los contenedores montan el código desde el clon (`apps/`, `overlays/`, `infra/`): borrar dentro de un clon en uso los rompe.
- Un clon con cambios sin commit o con un commit que no está en GitHub se respalda primero.
