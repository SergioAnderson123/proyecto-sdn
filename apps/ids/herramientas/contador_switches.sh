#!/usr/bin/env bash
# Tabla con los paquetes bloqueados (prio=PRIORIDAD_DROP) EN LOS 5 SWITCHES a la vez, refrescada cada 2s.
# switch-borde se consulta local (ya estás ahí); los otros 4, por SSH a su IP de administración.
#
# Variables: PRIORIDAD_DROP (42000), BRIDGE (br0), SW_CORE_1/2, SW_ACC_1/2 (IPs en 192.168.201.0/24).
set -euo pipefail

PRIORIDAD_DROP="${PRIORIDAD_DROP:-42000}"
BRIDGE="${BRIDGE:-br0}"
SW_CORE_1="${SW_CORE_1:-192.168.201.13}"
SW_CORE_2="${SW_CORE_2:-192.168.201.14}"
SW_ACC_1="${SW_ACC_1:-192.168.201.12}"
SW_ACC_2="${SW_ACC_2:-192.168.201.11}"
SSH_OPTS=(-o ControlMaster=auto -o ControlPersist=600 -o ControlPath="$HOME/.ssh/cm-%r@%h:%p" -o ConnectTimeout=3)

sudo -v 2>/dev/null || true   # cachea el sudo local para switch-borde antes del bucle

sumar_paquetes() {
  grep -oE "n_packets=[0-9]+" | grep -oE "[0-9]+" | awk '{s+=$1} END {print s+0}'
}

while true; do
  clear
  echo "Paquetes bloqueados por la regla DROP (prio=${PRIORIDAD_DROP}) en los 5 switches:"
  printf "%-14s %s\n" "SWITCH" "PAQUETES"
  salida=$(sudo ovs-ofctl -O OpenFlow13 dump-flows "$BRIDGE" 2>/dev/null | grep "priority=${PRIORIDAD_DROP}," || true)
  printf "%-14s %s\n" "switch-borde" "$(echo "$salida" | sumar_paquetes)"
  for par in "sw-core-1 $SW_CORE_1" "sw-core-2 $SW_CORE_2" "sw-acc-1 $SW_ACC_1" "sw-acc-2 $SW_ACC_2"; do
    set -- $par
    nombre="$1"; ip="$2"
    # Nota: dentro de $(...) no hay terminal real que ofrecer, así que -t no basta aquí para un password de
    # sudo interactivo: este bucle automático necesita sudo NOPASSWD en los switches, o un 'sudo -v' ya
    # cacheado desde otra sesión en esa misma tty remota (poco fiable). No se usa desde lab_monitor_tmux.sh
    # actualmente (ese usa 5 paneles separados en su lugar, donde sí se puede teclear el password).
    salida=$(ssh -t "${SSH_OPTS[@]}" "$ip" "sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} 2>/dev/null | grep priority=${PRIORIDAD_DROP}, || true" 2>/dev/null || echo "")
    printf "%-14s %s\n" "$nombre" "$(echo "$salida" | sumar_paquetes)"
  done
  sleep 2
done
