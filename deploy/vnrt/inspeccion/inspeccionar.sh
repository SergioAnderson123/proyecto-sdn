#!/bin/bash
# Inspeccion de SOLO LECTURA de las 14 VM del slice. Se ejecuta en switch-borde como ubuntu, junto a sonda.sh:
#   bash inspeccionar.sh             # estado y archivos de cada VM + ONOS + Policy Mapper
#   bash inspeccionar.sh --matriz    # ademas prueba desde h1 y h2 el acceso TCP a los 9 servicios (R2). OJO: genera trafico
#                                    # que Suricata ve; con reglas viejas de "port scan" R5 podria bloquear al host.
# La clave de ubuntu se pide una vez y no se guarda. Deja salida-<fecha>.tar.gz, que se analiza en la PC con analizar.py.
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
MATRIZ=0; [ "${1:-}" = "--matriz" ] && MATRIZ=1
command -v sshpass >/dev/null || { echo "Falta sshpass: sudo apt-get install -y sshpass"; exit 1; }
[ -n "${VM_PASS:-}" ] || { read -rs -p "Clave de ubuntu (SSH y sudo de las VM): " VM_PASS; echo; }
export SSHPASS="$VM_PASS"
SSH=(sshpass -e ssh -o ConnectTimeout=6 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o PubkeyAuthentication=no)
ONOS_URL="${ONOS_URL:-http://192.168.201.2:8181/onos}"
MAPPER="${MAPPER:-http://192.168.201.2:5000}"

SAL="salida-$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$SAL/vm" "$SAL/red"
SONDA="$(tr -d '\r' < sonda.sh)"

VMS="node-ctrl-1:192.168.201.1:ctrl_off node-ctrl-2:192.168.201.2:ctrl node-ctrl-3:192.168.201.3:ctrl_off
switch-borde:local:borde sw-core-1:192.168.201.13:switch sw-core-2:192.168.201.14:switch
sw-acc-1:192.168.201.12:switch sw-acc-2:192.168.201.11:switch
h1-profesor:192.168.201.21:host h2-alumno:192.168.201.22:host server:192.168.201.23:server
node-sec-1:192.168.201.31:sensor node-sec-2:192.168.201.32:sensor vm-atacante:10.20.11.203,203.0.113.103:atacante"

sondear() {   # nombre ip rol
  local nombre="$1" ips="$2" rol="$3" guion ip
  guion="export NOMBRE='$nombre' ROL='$rol'
$SONDA"
  if [ "$ips" = local ]; then
    printf '%s\n' "$VM_PASS" | sudo -S -p '' bash -c "$guion" >"$SAL/vm/$nombre.txt" 2>&1
  else
    for ip in ${ips//,/ }; do
      printf '%s\n' "$VM_PASS" | timeout 300 "${SSH[@]}" "ubuntu@$ip" \
        "IFS= read -r P; printf '%s\n' \"\$P\" | sudo -S -p '' bash -c $(printf '%q' "$guion")" >"$SAL/vm/$nombre.txt" 2>&1
      grep -q '^@@VM' "$SAL/vm/$nombre.txt" && break
    done
  fi
  if grep -q '^@@FIN' "$SAL/vm/$nombre.txt"; then echo "  ok      $nombre"; else echo "  FALLO   $nombre: $(tail -n1 "$SAL/vm/$nombre.txt")"; fi
}

echo "Inspeccionando las VM..."
for v in $VMS; do IFS=: read -r n i r <<<"$v"; sondear "$n" "$i" "$r"; done

echo "Consultando ONOS y el Policy Mapper (solo GET)..."
onos() { curl -s -m 20 -u "${ONOS_USER:-onos}:${ONOS_PASS:-rocks}" "$ONOS_URL$1" >"$SAL/red/$2.json"; }
onos /v1/devices devices; onos /v1/links links; onos /v1/hosts hosts; onos /v1/applications apps
onos /v1/flows flows; onos /v1/groups groups; onos /v1/network/configuration netcfg; onos /aaa/app/users aaa
for r in sessions events policy/efectiva; do curl -s -m 10 "$MAPPER/$r" >"$SAL/red/mapper_$(basename $r).json"; done
# la network-config puede traer claves de las apps: se ocultan
sed -i -E 's/("[A-Za-z_]*([Tt]oken|[Pp]assword|[Ss]ecret|[Cc]lave)[A-Za-z_]*" *: *)"[^"]*"/\1"<oculto>"/g' "$SAL"/red/*.json

if [ "$MATRIZ" = 1 ]; then
  echo "Matriz R2 desde h1 y h2..."
  for par in h1-profesor:192.168.201.21 h2-alumno:192.168.201.22; do
    IFS=: read -r n ip <<<"$par"
    "${SSH[@]}" "ubuntu@$ip" 'for s in 40:8001 40:8002 40:8003 50:8101 50:8102 50:8103 50:8104 50:8105 50:8480; do
      r=$(nc -zv -w 3 10.0.0.${s%:*} ${s#*:} 2>&1); case "$r" in *succeeded*|*refused*) e=permitido;; *"timed out"*) e=denegado;; *) e="?";; esac
      printf "@@MATRIZ\t%s\t10.0.0.%s\t%s\n" "'"$n"'" "$s" "$e"; done' >>"$SAL/red/matriz.txt" 2>&1
  done
fi

tar czf "$SAL.tar.gz" "$SAL"
echo; echo "Listo: $(readlink -f "$SAL.tar.gz")  ($(du -h "$SAL.tar.gz" | cut -f1))"
