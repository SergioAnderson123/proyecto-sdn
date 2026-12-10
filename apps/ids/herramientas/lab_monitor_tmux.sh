#!/usr/bin/env bash
# Dashboard en vivo de R5 con tmux: 4 paneles (atacante / Suricata / OVS-ONOS / integrador).
#
# Se ejecuta EN switch-borde (no en tu PC, tmux no corre en Windows):
#
#   cd ~/proyecto-sdn-redesign && git pull
#   bash apps/ids/herramientas/lab_monitor_tmux.sh
#
# El panel "atacante" te deja ya conectado por SSH a vm-atacante: ahí pegas el comando de ataque acotado
# (siempre con timeout, nunca --flood sin límite) cuando quieras lanzarlo. Los otros tres paneles solo
# observan (no lanzan nada por su cuenta): ahí ves la reacción en vivo de Suricata, OVS/ONOS y el integrador.
#
# Variables: SENSOR (192.168.201.31 = node-sec-1), ATACANTE (vm-atacante), PRIORIDAD_DROP (42000).
# SENSOR usa la IP porque switch-borde no resuelve "node-sec-1" por nombre (sin entrada en /etc/hosts).
set -euo pipefail

SENSOR="${SENSOR:-192.168.201.31}"
ATACANTE="${ATACANTE:-vm-atacante}"
PRIORIDAD_DROP="${PRIORIDAD_DROP:-42000}"
SESION="r5-lab"

if ! command -v tmux >/dev/null 2>&1; then
  echo "tmux no está instalado aquí. Instálalo con:  sudo apt install -y tmux" >&2
  exit 1
fi

tmux kill-session -t "$SESION" 2>/dev/null || true
tmux set -g mouse on   # permite cambiar de panel con un clic (si no, hay que usar Ctrl+B + flecha)

# Panel 0 (arriba-izq): atacante, listo para pegar el comando de ataque acotado
tmux new-session -d -s "$SESION" -n lab
tmux send-keys -t "$SESION:lab.0" "echo '--- ATACANTE: pega aqui el comando de ataque (con timeout) ---'; ssh ${ATACANTE}" C-m

# Panel 1 (arriba-der): alertas de Suricata en vivo
tmux split-window -h -t "$SESION:lab"
tmux send-keys -t "$SESION:lab.1" "echo '--- SURICATA (eve-alerts.json) ---'; ssh ${SENSOR} \"sudo docker exec r5-suricata tail -f /var/log/suricata/eve-alerts.json\"" C-m

# Panel 2 (abajo-izq): contador de paquetes bloqueados (OVS/ONOS), local en switch-borde
tmux split-window -v -t "$SESION:lab.0"
tmux send-keys -t "$SESION:lab.2" "echo '--- OVS/ONOS: paquetes bloqueados (prio=${PRIORIDAD_DROP}) ---'; sudo -v && watch -n1 \"sudo ovs-ofctl -O OpenFlow13 dump-flows br0 | grep priority=${PRIORIDAD_DROP}, || true\"" C-m

# Panel 3 (abajo-der): log del integrador en vivo
tmux split-window -v -t "$SESION:lab.1"
tmux send-keys -t "$SESION:lab.3" "echo '--- INTEGRADOR ---'; ssh ${SENSOR} \"sudo docker logs -f --tail 20 r5-integrador\"" C-m

tmux select-layout -t "$SESION:lab" tiled
tmux attach -t "$SESION"
