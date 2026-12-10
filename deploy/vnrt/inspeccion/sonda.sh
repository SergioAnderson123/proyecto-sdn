#!/bin/bash
# Sonda de SOLO LECTURA que corre (como root) dentro de cada VM. La envia inspeccionar.sh; no se instala nada.
# No crea, borra, reinicia ni modifica nada. Lineas "@@TIPO<TAB>campos" = datos para analizar.py; el resto es para leer.
# Variables: ROL = ctrl | ctrl_off | switch | borde | sensor | server | host | atacante ; NOMBRE = nombre de la VM
ROL="${ROL:-switch}"; NOMBRE="${NOMBRE:-$(hostname)}"
export LC_ALL=C
U=ubuntu; H=/home/ubuntu
d() { printf '@@%s' "$1"; shift; printf '\t%s' "$@"; printf '\n'; }
sec() { printf '\n### %s\n' "$*"; }
hay() { command -v "$1" >/dev/null 2>&1; }
t() { timeout 20 "$@"; }

# Hash identico al "blob" de git, para saber de que rama salio cada archivo (el segundo ignora CRLF)
hashear() {
  local f="$1" n a b
  case "$f" in *.pem|*.key|*.pass|*.p12|*.der|*.env|*/.env*|*.pyc|*.json.bak) return;; esac
  [ -f "$f" ] && [ -r "$f" ] || return
  n=$(stat -c%s "$f"); [ "$n" -le 2000000 ] || return
  a=$( { printf 'blob %s\0' "$n"; cat "$f"; } | sha1sum | cut -d' ' -f1)
  b=$( { printf 'blob %s\0' "$(tr -d '\r' <"$f" | wc -c)"; tr -d '\r' <"$f"; } | sha1sum | cut -d' ' -f1)
  d ARCHIVO "$a" "$b" "$n" "$f"
}

sonda() {
d VM "$NOMBRE" "$ROL" "$(hostname)" "$(date -u '+%F %T')" "$(uptime -s 2>/dev/null)"

sec "recursos"
d DISCO "$(df -P / | awk 'NR==2{print $5}')" "$(df -Ph / | awk 'NR==2{print $4}')"
free -h | sed -n 2p
ip -br addr
ip -br link | awk '{print $1, $3}' | while read -r i m; do d NIC "$i" "$m"; done
sec "rutas"; ip route

sec "clones de git"
find / -xdev -maxdepth 5 -type d -name .git 2>/dev/null | while read -r g; do
  r=$(dirname "$g")
  G=(git -c safe.directory='*' --no-optional-locks -C "$r")
  d CLON "$r" "$("${G[@]}" rev-parse --abbrev-ref HEAD 2>/dev/null)" "$("${G[@]}" rev-parse HEAD 2>/dev/null)" \
    "$("${G[@]}" log -1 --format='%ad %an: %s' --date=short 2>/dev/null)" "$(du -sh "$r" 2>/dev/null | cut -f1)"
  "${G[@]}" status --porcelain 2>/dev/null | head -60 | while IFS= read -r l; do
    d SUCIO "$r" "${l:0:2}" "${l:3}"
    [ -f "$r/${l:3}" ] && hashear "$r/${l:3}"
  done
done

if hay docker; then
  sec "docker"
  t docker ps -a --format '{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Label "com.docker.compose.project.working_dir"}}|{{.Ports}}' |
  while IFS='|' read -r n st stt img wd pts; do
    d CONT docker "$n" "$st" "$img" "$wd" "$pts" "$stt"
    t docker inspect "$n" --format '{{range .Mounts}}{{.Source}}|{{.Destination}}{{println}}{{end}}' | grep '|' | while IFS='|' read -r s dst; do
      d MONTAJE "$n" "$s" "$dst"; [ -f "$s" ] && hashear "$s"
    done
  done
  t docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | while read -r img tam; do d IMAGEN "$img" "$tam"; done
  t docker volume ls -q | while read -r v; do d VOLUMEN "$v"; done
  t docker system df 2>/dev/null
fi
if hay podman; then
  sec "podman del usuario $U"
  runuser -u $U -- env XDG_RUNTIME_DIR=/run/user/$(id -u $U) HOME=$H timeout 20 podman ps -a --format '{{.Names}}|{{.State}}|{{.Image}}|{{.Ports}}' 2>/dev/null |
  while IFS='|' read -r n st img pts; do d CONT podman "$n" "$st" "$img" "" "$pts" ""; done
  for n in $(runuser -u $U -- env XDG_RUNTIME_DIR=/run/user/$(id -u $U) HOME=$H timeout 20 podman ps -a --format '{{.Names}}' 2>/dev/null); do
    runuser -u $U -- env XDG_RUNTIME_DIR=/run/user/$(id -u $U) HOME=$H timeout 20 podman inspect "$n" --format '{{range .Mounts}}{{.Source}}|{{.Destination}}{{println}}{{end}}' 2>/dev/null |
    grep '|' | while IFS='|' read -r s dst; do d MONTAJE "$n" "$s" "$dst"; done
  done
  d LINGER "$(loginctl show-user $U -p Linger --value 2>/dev/null)"
fi

sec "servicios propios (unidades en /etc/systemd/system y del usuario)"
for f in /etc/systemd/system/*.service $H/.config/systemd/user/*.service; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  n=$(basename "$f")
  case "$f" in
    $H/*) ac=$(runuser -u $U -- env XDG_RUNTIME_DIR=/run/user/$(id -u $U) systemctl --user is-active "$n" 2>/dev/null); en=$(find $H/.config/systemd/user -type l -name "$n" | grep -q . && echo enabled || echo disabled); amb=usuario;;
    *) ac=$(systemctl is-active "$n" 2>/dev/null); en=$(systemctl is-enabled "$n" 2>/dev/null); amb=sistema;;
  esac
  d UNIT "$amb" "$n" "$ac" "$en" "$(grep -m1 '^ExecStart=' "$f" | cut -d= -f2-)"
  grep -E '^(Environment=|WorkingDirectory=)' "$f" | sed 's/^/    /'
done

sec "procesos relevantes"
ps -eo pid=,user=,lstart=,args= | grep -E 'python|wpa_supplicant|suricata|vigilante|hping|nmap|tcpdump|http\.server|dhclient|tmux|ansible' | grep -vE 'grep|sonda|networkd-dispatcher|unattended-upgrade' |
  cut -c1-220 | while IFS= read -r l; do d PROC "$l"; done

sec "puertos TCP en escucha"
ss -ltnpH | awk '{print $4"\t"$6}' | sed -E 's/users:\(\("([^"]+)".*/\1/' | sort -u | while IFS=$'\t' read -r a p; do d PUERTO "$a" "$p"; done

sec "tareas programadas"
for u in root $U; do crontab -l -u $u 2>/dev/null | grep -vE '^\s*(#|$)' | while IFS= read -r l; do d CRON "$u" "$l"; done; done

sec "archivos desplegados fuera de git"
for dir in /opt/vigilante /opt/panel-red /opt/portal /etc/vigilante /etc/panel-red; do
  [ -d "$dir" ] && find "$dir" -type f ! -path '*__pycache__*' 2>/dev/null | head -80 | while IFS= read -r f; do hashear "$f"; done
done
find /usr/local/sbin /usr/local/bin -maxdepth 1 -type f \( -name 'r1*' -o -name 'r5*' -o -name '*.py' -o -name '*.sh' \) 2>/dev/null | while IFS= read -r f; do hashear "$f"; done
# todo lo suelto en /home/ubuntu que no sea un clon ni una carpeta oculta
find $H -maxdepth 3 \( -name '.*' -o -type d -exec test -d '{}/.git' \; \) -prune -o -type f -print 2>/dev/null | head -200 | while IFS= read -r f; do hashear "$f"; done

sec "contenido de /home/ubuntu y restos en /tmp"
find $H /tmp /root -mindepth 1 -maxdepth 1 ! -name '.*' ! -name 'systemd-*' ! -name 'snap*' 2>/dev/null | while IFS= read -r e; do
  d HOME "$([ -d "$e" ] && echo dir || echo archivo)" "$(du -sh "$e" 2>/dev/null | cut -f1)" "$(date -r "$e" '+%F')" "$e"
done

case "$ROL" in
switch|borde)
  sec "Open vSwitch"
  for b in $(ovs-vsctl list-br 2>/dev/null); do
    d OVS "$b" "$(ovs-vsctl get-controller "$b" | tr '\n' ' ')" "$(ovs-vsctl get-fail-mode "$b")" \
      "$(ovs-vsctl --columns=is_connected list controller | awk '{print $3}' | tr '\n' ' ')" "$(ovs-vsctl get bridge "$b" datapath_id | tr -d '"')"
    ovs-vsctl list-ports "$b" | tr '\n' ' '; echo
    F=$(ovs-ofctl -O OpenFlow13 dump-flows "$b" 2>/dev/null | grep -v '^OFPST')
    d OVSFLUJOS "$b" "$(grep -c . <<<"$F")" "$(grep -c 'NORMAL' <<<"$F")" "$(grep -c 'priority=41000' <<<"$F")" "$(grep -c 'priority=41001' <<<"$F")" "$(grep -c 'priority=42000' <<<"$F")"
    grep -E 'priority=(41000|41001|42000)' <<<"$F" | sed -E 's/cookie=[^,]+, //' | head -40
  done
  ;;
esac

case "$ROL" in
ctrl)
  sec "LDAP: ubicacion de cada identidad (MAC, switch, puerto)"
  t docker exec ldap ldapsearch -x -H ldap://localhost -D cn=admin,dc=example,dc=org -w admin -LLL -o ldif-wrap=no -b dc=example,dc=org '(uid=*)' uid description physicalDeliveryOfficeName roomNumber 2>/dev/null |
  awk 'BEGIN{RS="";FS="\n"}{u="";m="";s="";p="";for(i=1;i<=NF;i++){split($i,a,": ");if(a[1]=="uid")u=a[2];if(a[1]=="description")m=a[2];if(a[1]=="physicalDeliveryOfficeName")s=a[2];if(a[1]=="roomNumber")p=a[2]} if(u!="")printf "@@LDAP\t%s\t%s\t%s\t%s\n",u,m,s,p}'
  sec "claves del Policy Mapper (solo si estan definidas)"
  t docker inspect policy_mapper --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep -E '^[A-Z0-9_]*TOKEN=' | while IFS='=' read -r k v; do d CLAVE "$k" "$([ -n "$v" ] && echo definida || echo vacia)"; done
  d MAB "$(t docker inspect r2-mab-vm --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' 2>/dev/null)"
  sec "policy.local.yaml en uso"
  find $H -maxdepth 4 -name policy.local.yaml 2>/dev/null | while IFS= read -r f; do echo "== $f"; cat "$f"; done
  ;;
sensor)
  sec "R4/R5: reglas, interfaces y estado del integrador"
  t docker exec r5-suricata cat /opt/r5/local.rules >/tmp/.sonda_rules 2>/dev/null && { hashear /tmp/.sonda_rules; grep -E 'sid: *900002[01]' /tmp/.sonda_rules | while IFS= read -r l; do d REGLA_R4 "$l"; done; d NREGLAS "$(grep -c '^alert' /tmp/.sonda_rules)"; }
  rm -f /tmp/.sonda_rules
  for i in ens4 ens5; do [ -e /sys/class/net/$i ] && d ESPEJONIC "$i" "$(cat /sys/class/net/$i/operstate)" "$(cat /sys/class/net/$i/statistics/rx_packets)"; done
  t docker inspect r5-integrador --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep -q '^R5_TOKEN=.' && d CLAVE R5_TOKEN definida || d CLAVE R5_TOKEN vacia
  t docker exec r5-integrador r5ctl estado 2>&1 | head -30
  t docker exec r5-suricata tail -n 60 /var/log/suricata/stats.log 2>/dev/null | grep -E 'kernel_(packets|drops)'
  t docker logs --since 2h r5-integrador 2>&1 | grep -iE 'error|exception|traceback|403|rechaz' | tail -8
  ;;
server)
  sec "red de servicios"
  ip -4 -br addr show ens4
  for f in /etc/netplan/*.yaml; do echo "== $f"; cat "$f"; done
  sec "respuesta local de cada servicio"
  for s in 10.0.0.40:8001 10.0.0.40:8002 10.0.0.40:8003 10.0.0.50:8101 10.0.0.50:8102 10.0.0.50:8103 10.0.0.50:8104 10.0.0.50:8105 10.0.0.50:8480 10.0.0.60:8080; do
    p=http; [ "$s" = 10.0.0.60:8080 ] && p=https
    d SERVICIO "$s" "$(curl -sk -o /dev/null -m 3 -w '%{http_code}' $p://$s/)"
  done
  ;;
host)
  sec "802.1X del host"
  d AGENTE "$(curl -s -m 4 http://127.0.0.1:8080/api/estado | tr -d '\n' | cut -c1-600)"
  ls -1 $H/supp $H/supp/certs 2>/dev/null
  ip -4 -br addr show ens4; ip netns list 2>/dev/null
  ;;
atacante)
  sec "herramientas y gateway virtual"
  for h in nmap hping3 sqlmap curl scapy; do d HERRAMIENTA "$h" "$(hay $h && echo si || echo no)"; done
  ip neigh show 203.0.113.254; ip route get 10.0.0.10
  ;;
esac
d FIN "$NOMBRE"
}

# Ninguna clave sale en el informe
sonda 2>&1 | sed -E 's/((TOKEN|PASS|PASSWORD|SECRET|CLAVE)[A-Z_]*=)[^ "'\''\t]+/\1<oculto>/g; s/(sshpass -p ?)[^ ]+/\1<oculto>/g'
