#!/usr/bin/env bash
# Cola de alertas de Suricata de un sensor, filtradas con jq (timestamp/origen/destino/firma/severidad)
# en vez del JSON crudo completo. Si no hay jq instalado aquí, muestra el JSON crudo tal cual.
#
# Uso: bash alertas_filtradas.sh <ip-del-sensor>
set -euo pipefail
SENSOR="${1:?uso: alertas_filtradas.sh <ip-del-sensor>}"
SSH_OPTS=(-o ControlMaster=auto -o ControlPersist=600 -o ControlPath="$HOME/.ssh/cm-%r@%h:%p" -o ConnectTimeout=5)

echo "--- SURICATA ($SENSOR) ---"
# -t: el comando remoto usa sudo, que necesita una pseudo-terminal para pedir el password si no está cacheado.
# Con -t, el prompt de sudo ("[sudo] password...") se mezcla en el mismo flujo que la salida real: el grep
# descarta cualquier línea que no empiece con '{' (JSON) antes de que jq (o el cat de respaldo) la vea.
ssh -t "${SSH_OPTS[@]}" "$SENSOR" "sudo docker exec r5-suricata tail -f /var/log/suricata/eve-alerts.json" \
  | grep --line-buffered '^{' \
  | (command -v jq >/dev/null 2>&1 \
       && jq -c --unbuffered 'select(.event_type=="alert") | {ts:.timestamp, src:.src_ip, dst:.dest_ip, sig:.alert.signature, sev:.alert.severity}' \
       || cat)
