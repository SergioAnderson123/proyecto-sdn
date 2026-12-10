#!/usr/bin/env bash
# Tabla IP/MAC que ONOS conoce ahora mismo (/onos/v1/hosts), refrescada cada 2s.
# Util para ver en vivo cuando una IP cambia de MAC (suplantacion ARP).
set -euo pipefail
ONOS_USER="${ONOS_USER:-onos}"
ONOS_PASS="${ONOS_PASS:-rocks}"
ONOS_URL="${ONOS_URL:-http://localhost:8181/onos/v1}"
BASE="${ONOS_URL%%,*}"

while true; do
  clear
  echo "ONOS hosts (${BASE}/hosts):"
  printf "%-18s %s\n" "MAC" "IP(s)"
  curl -s -u "${ONOS_USER}:${ONOS_PASS}" "${BASE}/hosts" \
    | python3 -c "
import json, sys
try:
    datos = json.load(sys.stdin)
except ValueError:
    print('(respuesta invalida de ONOS)')
    sys.exit(0)
for h in datos.get('hosts', []):
    print('{:<18} {}'.format(h.get('mac', '?'), h.get('ipAddresses', [])))
" 2>/dev/null || echo "(no se pudo consultar ONOS)"
  sleep 2
done
