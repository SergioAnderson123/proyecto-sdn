#!/usr/bin/env bash
# Banner informativo del panel "atacante": vm-atacante no es alcanzable desde switch-borde (red externa,
# 203.0.113.0/24), así que este panel NO intenta SSH. El ataque se lanza en otra terminal, desde tu PC.
set -euo pipefail
cat <<'EOF'
=====================================
       VM-ATACANTE — R5
=====================================
IP:        203.0.113.103
Interfaz:  ens4 (red externa, fuera del alcance de switch-borde)

Este panel NO se conecta por SSH: lanza el ataque en OTRA terminal,
desde tu PC:

    ssh vm-atacante

Ejemplos (siempre acotados con timeout, nunca --flood sin límite):
  ICMP:     timeout 30 hping3 -1 --flood -d 1400 203.0.113.101
  UDP:      timeout 30 hping3 -2 --flood -p 8101 203.0.113.101
  TCP SYN:  timeout 30 hping3 -S -p 8101 --flood 203.0.113.101
  HTTP:     curl -s http://203.0.113.101/
=====================================
EOF
