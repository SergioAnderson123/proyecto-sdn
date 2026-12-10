#!/bin/bash
# Mata cualquier prueba de esta carpeta que haya quedado corriendo (equivalente al boton STOP del War Room).
# Se corre en la misma VM donde se lanzo la prueba (vm-atacante o server).
set -u
for patron in icmp_flood.py udp_flood.py syn_flood.py ddos_distribuido.py escaneos_sigilosos.py c2_simulado.py eicar_server.py \
              ssh_brute_force.py http_reconocimiento.py directory_traversal.py http_exploit_attempts.py slowloris.py \
              http_flood.py tls_sni.py blacklist_destino.py; do
  if pgrep -f "$patron" >/dev/null 2>&1; then
    echo "parando: $patron"
    sudo pkill -f "$patron" 2>/dev/null || pkill -f "$patron"
  fi
done
echo "listo."
