#!/usr/bin/env bash
# SDN Security Operations: dashboard tmux multi-ventana para las pruebas de R5/R4.
#
# Se ejecuta EN switch-borde (no en tu PC, tmux no corre en Windows):
#
#   cd ~/proyecto-sdn-redesign && git pull
#   bash apps/ids/herramientas/lab_monitor_tmux.sh
#
# Ventanas (Ctrl+B seguido del número para saltar; Ctrl+B D para salir sin cerrar la sesión):
#   0 general    - aviso del atacante + Suricata (sensor1) + OVS/ONOS (prio DROP) + integrador (sensor1)
#   1 switches   - contador de paquetes bloqueados EN LOS 5 SWITCHES a la vez
#   2 arp-l2     - detector de ARP spoofing en vivo + tabla IP/MAC de ONOS
#   3 r4         - h1-profesor, h2-alumno, mitigación en sw-acc-1 (DDoS intranet), alertas (sensor1)
#   4 integrador - logs del integrador en los dos sensores lado a lado (alerta -> bloqueo -> ONOS -> OVS)
#
# vm-atacante vive en la red externa (203.0.113.0/24), no en la de administracion (192.168.201.0/24, donde
# `nmap -sn` no la muestra). switch-borde SI la alcanza por su interfaz externa: el ataque se lanza en OTRA
# terminal, como segundo salto desde switch-borde: ssh ubuntu@203.0.113.103
#
# Las alertas de Suricata se muestran filtradas con jq (timestamp/origen/destino/firma/severidad) en vez
# del JSON crudo completo. Si switch-borde no tiene jq, alertas_filtradas.sh cae a JSON crudo solo (avisa aquí
# igual, para que lo instales si quieres la vista filtrada):  sudo apt install -y jq
#
# Variables: SENSOR1 (192.168.201.31=node-sec-1), SENSOR2 (192.168.201.32=node-sec-2, opcional),
# PRIORIDAD_DROP (42000), BRIDGE (br0), SW_CORE_1/2, SW_ACC_1/2, H1_PROFESOR, H2_ALUMNO (ver defaults abajo).
set -euo pipefail

SENSOR1="${SENSOR1:-192.168.201.31}"
SENSOR2="${SENSOR2:-192.168.201.32}"
PRIORIDAD_DROP="${PRIORIDAD_DROP:-42000}"
BRIDGE="${BRIDGE:-br0}"
SW_CORE_1="${SW_CORE_1:-192.168.201.13}"
SW_CORE_2="${SW_CORE_2:-192.168.201.14}"
SW_ACC_1="${SW_ACC_1:-192.168.201.12}"
SW_ACC_2="${SW_ACC_2:-192.168.201.11}"
H1_PROFESOR="${H1_PROFESOR:-192.168.201.21}"
H2_ALUMNO="${H2_ALUMNO:-192.168.201.22}"
ONOS_URL="${ONOS_URL:-http://192.168.201.2:8181/onos/v1}"   # ONOS no corre en switch-borde: infra/ids/.env es de los sensores, no se usa aquí
SESION="r5-lab"

ALERTAS_SCRIPT="apps/ids/herramientas/alertas_filtradas.sh"
CONTADOR_SCRIPT="apps/ids/herramientas/contador_switches.sh"
ARP_DETECTOR="apps/ids/herramientas/detectar_arp_spoofing.py"
ARP_HOSTS="apps/ids/herramientas/tabla_hosts_onos.sh"
BANNER_ATACANTE="apps/ids/herramientas/banner_atacante.sh"

for bin in tmux ssh; do
  if ! command -v "$bin" >/dev/null 2>&1; then
    echo "Falta '$bin'. Instala con: sudo apt install -y tmux openssh-client" >&2
    exit 1
  fi
done
for f in "$ALERTAS_SCRIPT" "$CONTADOR_SCRIPT" "$ARP_DETECTOR" "$ARP_HOSTS" "$BANNER_ATACANTE"; do
  if [[ ! -f "$f" ]]; then
    echo "No encuentro $f (¿estás en ~/proyecto-sdn-redesign y ya hiciste git pull?)" >&2
    exit 1
  fi
done
if ! command -v jq >/dev/null 2>&1; then
  echo "AVISO: jq no está instalado aquí; las alertas se verán como JSON crudo. Instala con: sudo apt install -y jq" >&2
fi

# Reutiliza una sola conexión SSH por host (ControlMaster): el password solo se pide una vez por host, no en
# cada reconexión del watch/tail. ServerAlive* evita que una conexión larga (tail -f, watch) se caiga sola.
mkdir -p ~/.ssh
SSH_OPTS=(-o ControlMaster=auto -o ControlPersist=600 -o "ControlPath=$HOME/.ssh/cm-%r@%h:%p" \
          -o ConnectTimeout=6 -o ServerAliveInterval=30 -o ServerAliveCountMax=3)
# -t fuerza una pseudo-terminal: SIN ella, un comando remoto con 'sudo' no tiene donde pedir el password
# (falla con "pam_unix(sudo:auth): conversation failed" y la sesion se cierra, viendose como "Connection closed").
# La conexion maestra (-fN, sin comando) NO debe llevar -t.
SSH=(ssh -t "${SSH_OPTS[@]}")
SSH_MASTER=(ssh "${SSH_OPTS[@]}")

# Pre-establece la conexión maestra UNA vez por host, ANTES de abrir ningún panel: si varios paneles de tmux
# intentan abrir SSH al mismo host en el mismo instante (p.ej. varios paneles apuntan a SENSOR1), pueden
# chocar por el mismo socket de ControlMaster y alguno recibe "Connection closed". Así, el password se pide
# aquí una sola vez por host, en esta terminal, y todos los paneles reutilizan la conexión ya abierta.
echo "Estableciendo SSH con cada host (una vez; los paneles de tmux la van a reutilizar)..."
for host in "$SENSOR1" "$SENSOR2" "$H1_PROFESOR" "$H2_ALUMNO" "$SW_ACC_1" "$SW_ACC_2" "$SW_CORE_1" "$SW_CORE_2"; do
  echo "  -> $host"
  "${SSH_MASTER[@]}" -fN "$host" \
    || echo "     AVISO: no se pudo preestablecer SSH con $host (revisa password/conectividad)" >&2
done

tmux kill-session -t "$SESION" 2>/dev/null || true
tmux set -g mouse on   # permite cambiar de panel con un clic (si no, Ctrl+B + flecha)

# ---------------------------------------------------------------- ventana 0: general
tmux new-session -d -s "$SESION" -n general
tmux send-keys -t "$SESION:general.0" "bash $BANNER_ATACANTE" C-m

tmux split-window -h -t "$SESION:general"
tmux send-keys -t "$SESION:general.1" "bash $ALERTAS_SCRIPT $SENSOR1" C-m

tmux split-window -v -t "$SESION:general.0"
tmux send-keys -t "$SESION:general.2" "echo '--- OVS/ONOS switch-borde: paquetes bloqueados (prio=${PRIORIDAD_DROP}) ---'; sudo -v && watch -n1 \"sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true\"" C-m

tmux split-window -v -t "$SESION:general.1"
tmux send-keys -t "$SESION:general.3" "echo '--- INTEGRADOR (sensor1) ---'; ${SSH[*]} $SENSOR1 \"sudo docker logs -f --tail 20 r5-integrador\"" C-m
tmux select-layout -t "$SESION:general" tiled

# ---------------------------------------------------------------- ventana 1: switches (5 paneles, uno por switch)
# switch-borde es local (ya estás ahí); los otros 4 reutilizan la conexión SSH preestablecida arriba, así que
# no deberían volver a pedir password (solo el sudo remoto, una vez por panel, se cachea con 'sudo -v').
tmux new-window -t "$SESION" -n switches
tmux send-keys -t "$SESION:switches.0" "echo '--- switch-borde (prio=${PRIORIDAD_DROP}) ---'; sudo -v && watch -n1 \"sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true\"" C-m
tmux split-window -h -t "$SESION:switches"
tmux send-keys -t "$SESION:switches.1" "echo '--- sw-core-1 (prio=${PRIORIDAD_DROP}) ---'; ${SSH[*]} $SW_CORE_1 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux split-window -v -t "$SESION:switches.0"
tmux send-keys -t "$SESION:switches.2" "echo '--- sw-core-2 (prio=${PRIORIDAD_DROP}) ---'; ${SSH[*]} $SW_CORE_2 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux split-window -v -t "$SESION:switches.1"
tmux send-keys -t "$SESION:switches.3" "echo '--- sw-acc-1 (prio=${PRIORIDAD_DROP}) ---'; ${SSH[*]} $SW_ACC_1 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux split-window -v -t "$SESION:switches.3"
tmux send-keys -t "$SESION:switches.4" "echo '--- sw-acc-2 (prio=${PRIORIDAD_DROP}) ---'; ${SSH[*]} $SW_ACC_2 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux select-layout -t "$SESION:switches" tiled

# ---------------------------------------------------------------- ventana 2: ARP / L2
# ARP_CONFIABLES: los gateways virtuales (misma MAC en ambas subredes) nunca generan trafico propio, asi que
# ONOS no los "aprende" solos - sin esto, la primera suplantacion se veria como "IP nueva, sin baseline".
ARP_CONFIABLES_DEFAULT="10.0.1.254=02:00:5e:00:00:fe,10.0.2.254=02:00:5e:00:00:fe"
# El detector tiene que correr EN el sensor (no en switch-borde): su inyeccion de alerta hace
# 'docker exec r5-suricata' local al proceso, y ese contenedor vive en node-sec-1/2, no aqui.
# 'sudo -v' primero cachea el password en esta misma sesion/tty: el docker exec interno del script llega
# con stdin ya ocupado (envia la alerta por pipe), asi que no podria pedir el password el solo.
REPO_SENSOR="proyecto-sdn"
tmux new-window -t "$SESION" -n arp-l2
tmux send-keys -t "$SESION:arp-l2.0" "echo '--- DETECTOR ARP SPOOFING (en $SENSOR1) ---'; ${SSH[*]} $SENSOR1 \"cd ~/$REPO_SENSOR && sudo -v && ONOS_URL=$ONOS_URL ARP_CONFIABLES='${ARP_CONFIABLES:-$ARP_CONFIABLES_DEFAULT}' python3 $ARP_DETECTOR\"" C-m
tmux split-window -h -t "$SESION:arp-l2"
tmux send-keys -t "$SESION:arp-l2.1" "ONOS_URL=$ONOS_URL bash $ARP_HOSTS" C-m
tmux select-layout -t "$SESION:arp-l2" even-horizontal

# ---------------------------------------------------------------- ventana 3: R4 (DDoS intranet)
tmux new-window -t "$SESION" -n r4
tmux send-keys -t "$SESION:r4.0" "echo '--- h1-profesor (origen interno) ---'; ${SSH[*]} $H1_PROFESOR" C-m
tmux split-window -h -t "$SESION:r4"
tmux send-keys -t "$SESION:r4.1" "echo '--- h2-alumno (trafico legitimo de referencia) ---'; ${SSH[*]} $H2_ALUMNO" C-m
tmux split-window -v -t "$SESION:r4.0"
# Sin 'sudo -v' local: este panel no ejecuta nada localmente, todo es remoto via SSH a sw-acc-1. Un
# 'sudo -v' local aqui pedia su propio password (sudo escribe el prompt directo a /dev/tty, ignorando
# 2>/dev/null) justo antes del prompt real de la sesion SSH, pareciendo un solo intento fallido.
tmux send-keys -t "$SESION:r4.2" "echo '--- sw-acc-1: paquetes bloqueados (prio=${PRIORIDAD_DROP}) ---'; ${SSH[*]} $SW_ACC_1 \"sudo -v; watch -n1 'sudo ovs-ofctl -O OpenFlow13 dump-flows ${BRIDGE} | grep priority=${PRIORIDAD_DROP}, || true'\"" C-m
tmux split-window -v -t "$SESION:r4.1"
tmux send-keys -t "$SESION:r4.3" "bash $ALERTAS_SCRIPT $SENSOR1" C-m
tmux select-layout -t "$SESION:r4" tiled

# ---------------------------------------------------------------- ventana 4: integrador (los dos sensores)
tmux new-window -t "$SESION" -n integrador
tmux send-keys -t "$SESION:integrador.0" "echo '--- INTEGRADOR node-sec-1 ---'; ${SSH[*]} $SENSOR1 \"sudo docker logs -f --tail 30 r5-integrador\"" C-m
tmux split-window -h -t "$SESION:integrador"
tmux send-keys -t "$SESION:integrador.1" "echo '--- INTEGRADOR node-sec-2 ---'; ${SSH[*]} $SENSOR2 \"sudo docker logs -f --tail 30 r5-integrador\"" C-m

tmux select-window -t "$SESION:general"
echo "Dashboard listo. Ventanas: 0 general | 1 switches | 2 arp-l2 | 3 r4 | 4 integrador"
tmux attach -t "$SESION"
