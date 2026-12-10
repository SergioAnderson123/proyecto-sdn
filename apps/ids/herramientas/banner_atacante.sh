#!/usr/bin/env bash
# Banner informativo del panel "atacante": switch-borde SI alcanza vm-atacante (tiene una interfaz hacia la
# red externa 203.0.113.0/24, aparte de la de administracion 192.168.201.0/24 que usan los demas paneles),
# pero este panel NO intenta SSH solo para no competir con la terminal donde lanzas el ataque a mano.
set -euo pipefail
cat <<'EOF'
=====================================
       VM-ATACANTE — R5
=====================================
IP:        203.0.113.103
Interfaz:  ens4 (red externa)

Este panel NO se conecta por SSH: lanza el ataque en OTRA terminal,
desde switch-borde (segundo salto, con tu usuario ubuntu):

    ssh ubuntu@203.0.113.103

Ejemplos (siempre acotados con timeout, nunca --flood sin límite):
  ICMP:     timeout 30 hping3 -1 --flood -d 1400 203.0.113.101
  UDP:      timeout 30 hping3 -2 --flood -p 8101 203.0.113.101
  TCP SYN:  timeout 30 hping3 -S -p 8101 --flood 203.0.113.101
  HTTP:     curl -s http://203.0.113.101/
=====================================
EOF
