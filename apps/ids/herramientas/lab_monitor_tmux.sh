#!/usr/bin/env bash
# SDN Security Operations: dashboard tmux multi-ventana para las pruebas de R5/R4.
#
# Se ejecuta EN switch-borde (no en tu PC, tmux no corre en Windows):
#
#   cd ~/proyecto-sdn-redesign && git pull
#   bash apps/ids/herramientas/lab_monitor_tmux.sh
#
# Ventanas (Ctrl+B seguido del número para saltar; Ctrl+B D para salir sin cerrar la sesión):
#   0 general   - atacante + Suricata + OVS/ONOS (prio DROP) + integrador      (como antes)
#   1 switches  - contador de paquetes bloqueados EN LOS 5 SWITCHES a la vez
#   2 arp-l2    - detector de ARP spoofing en vivo + tabla IP/MAC de ONOS
#   3 r4        - h1-profesor, h2-alumno, mitigación en sw-acc-1/2 (DDoS intranet)
#
# El panel "atacante" te deja ya conectado por SSH a vm-atacante: ahí pegas el comando de ataque acotado
# (siempre con timeout, nunca --flood sin límite). Los demás paneles solo observan.
#
# Las alertas de Suricata se muestran filtradas con jq (timestamp/origen/destino/firma/severidad) en vez
# del JSON crudo completo, para no perderse entre eventos. Si switch-borde no tiene jq, instálalo con:
#   sudo apt install -y jq
#
# Variables: SENSOR (192.168.201.31=node-sec-1), ATACANTE (IP de administración de vm-atacante, SIN default:
# switch-borde no resuelve "vm-atacante" por nombre), PRIORIDAD_DROP (42000), BRIDGE (br0).
# IPs de los switches (sw-core-1/2, sw-acc-1/2) y hosts (h1-profesor, h2-alumno): ver abajo, overridables.
set -euo pipefail

SENSOR="${SENSOR:-192.168.201.31}"
ATACANTE="${ATACANTE:-}"
PRIORIDAD_DROP="${PRIORIDAD_DROP:-42000}"
BRIDGE="${BRIDGE:-br0}"
SW_CORE_1="${SW_CORE_1:-192.168.201.13}"
SW_CORE_2="${SW_CORE_2:-192.168.201.14}"
SW_ACC_1="${SW_ACC_1:-192.168.201.12}"
SW_ACC_2="${SW_ACC_2:-192.168.201.11}"
H1_PROFESOR="${H1_PROFESOR:-192.168.201.21}"
H2_ALUMNO="${H2_ALUMNO:-192.168.201.22}"
SESION="r5-lab"

if ! command -v tmux >/dev/null 2>&1; then
  echo "tmux no está instalado aquí. Instálalo con:  sudo apt install -y tmux" >&2
  exit 1
fi
if [ -z "$ATACANTE" ]; then
  echo "AVISO: no se definió ATACANTE (IP de administración de vm-atacante en 192.168.201.0/24)." >&2
  echo "       El panel de atacante va a fallar al resolver 'vm-atacante' por nombre. Corre con:" >&2
  echo "       ATACANTE=192.168.201.XX bash apps/ids/herramientas/lab_monitor_tmux.sh" >&2
  ATACANTE="vm-atacante"   # se deja el nombre: al menos el resto del dashboard funciona mientras se confirma la IP
fi

# Reutiliza una sola conexión SSH por host (ControlMaster): el password solo se pide una vez por host,
# no en cada reconexión del watch/tail. El socket vive en ~/.ssh, igual que el resto de tu configuración SSH.
mkdir -p ~/.ssh
SSH_OPTS=(-o ControlMaster=auto -o ControlPersist=600 -o ControlPath=~/.ssh/cm-%r@%h:%p -o ConnectTimeout=5)
SSH="ssh ${SSH_OPTS[*]}"

tmux kill-session -t "$SESION" 2>/dev/null || true
tmux set -g mouse on   # permite cambiar de panel con un clic (si no, Ctrl+B + flecha)

ALERTAS="bash apps/ids/herramientas/alertas_filtradas.sh"

# ---------------------------------------------------------------- ventana 0: general
tmux new-session -d -s "$SESION" -n general
tmux send-keys -t "$SESION:general.0" "echo '--- ATACANTE ($ATACANTE): pega aqui el comando de ataque (con timeout) ---'; $SSH $ATACANTE" C-m

tmux split-window -h -t "$SESION:general"
tmux send-keys -t "$SESION:general.1" "$ALERTAS $SENSOR" C-m

tmux split-window -v -t "$SESION:general.0"
tmux send-keys -t "$SESION:general.2" "echo '--- OVS/ONOS switch-borde: paquetes bloqueados (prio=${PRIORIDAD_DROP}) ---'; sudo -v && watch -n1 \"sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true\"" C-m

tmux split-window -v -t "$SESION:general.1"
tmux send-keys -t "$SESION:general.3" "echo '--- INTEGRADOR ---'; $SSH $SENSOR \"sudo docker logs -f --tail 20 r5-integrador\"" C-m
tmux select-layout -t "$SESION:general" tiled

# ---------------------------------------------------------------- ventana 1: switches (los 5 a la vez)
tmux new-window -t "$SESION" -n switches
tmux send-keys -t "$SESION:switches" "PRIORIDAD_DROP=$PRIORIDAD_DROP BRIDGE=$BRIDGE SW_CORE_1=$SW_CORE_1 SW_CORE_2=$SW_CORE_2 SW_ACC_1=$SW_ACC_1 SW_ACC_2=$SW_ACC_2 bash apps/ids/herramientas/contador_switches.sh" C-m

# ---------------------------------------------------------------- ventana 2: ARP / L2
tmux new-window -t "$SESION" -n arp-l2
tmux send-keys -t "$SESION:arp-l2.0" "echo '--- DETECTOR ARP SPOOFING (local, no requiere SSH extra) ---'; set -a; . infra/ids/.env 2>/dev/null; set +a; python3 apps/ids/herramientas/detectar_arp_spoofing.py" C-m
tmux split-window -h -t "$SESION:arp-l2"
tmux send-keys -t "$SESION:arp-l2.1" "set -a; . infra/ids/.env 2>/dev/null; set +a; bash apps/ids/herramientas/tabla_hosts_onos.sh" C-m
tmux select-layout -t "$SESION:arp-l2" even-horizontal

# ---------------------------------------------------------------- ventana 3: R4 (DDoS intranet)
tmux new-window -t "$SESION" -n r4
tmux send-keys -t "$SESION:r4.0" "echo '--- h1-profesor (origen interno) ---'; $SSH $H1_PROFESOR" C-m
tmux split-window -h -t "$SESION:r4"
tmux send-keys -t "$SESION:r4.1" "echo '--- h2-alumno (trafico legitimo de referencia) ---'; $SSH $H2_ALUMNO" C-m
tmux split-window -v -t "$SESION:r4.0"
tmux send-keys -t "$SESION:r4.2" "echo '--- sw-acc-1: paquetes bloqueados (prio=${PRIORIDAD_DROP}) ---'; sudo -v 2>/dev/null; $SSH $SW_ACC_1 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux split-window -v -t "$SESION:r4.1"
tmux send-keys -t "$SESION:r4.3" "$ALERTAS $SENSOR" C-m
tmux select-layout -t "$SESION:r4" tiled

tmux select-window -t "$SESION:general"
tmux attach -t "$SESION"
