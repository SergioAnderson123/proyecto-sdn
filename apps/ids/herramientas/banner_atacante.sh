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

Objetivo correcto: 10.0.0.10 (server, dentro de HOME_NET=10.0.0.0/24).
local.rules exige trafico EXTERNAL_NET(203.0.113.0/24) -> HOME_NET: un IP
de la propia red externa (ej. 203.0.113.101) NUNCA dispara la regla.

Ejemplos (siempre acotados con timeout, nunca --flood sin límite; usa
'sudo' con hping3, si no falla con "can't open raw socket"):
  ICMP:     sudo timeout 30 hping3 -1 --flood -d 1400 10.0.0.10
  UDP:      sudo timeout 30 hping3 -2 --flood -p 8101 10.0.0.10
  TCP SYN:  sudo timeout 30 hping3 -S -p 8101 --flood 10.0.0.10
  HTTP:     curl -s http://10.0.0.10/
=====================================
EOF
