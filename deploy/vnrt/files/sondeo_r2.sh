#!/bin/bash
# Sondeo de R2 desde un host: que servicios alcanza con nc y si coincide con la matriz de su rol.
# Uso (desde el borde):  ssh ubuntu@192.168.201.22 'bash -s' < sondeo_r2.sh
# El rol sale de la sesion del Policy Mapper para la MAC de ens4. Matriz de overlays/r2-policy/policy.yaml.
IFACE=ens4
MAPPER=http://192.168.201.2:5000
MAC=$(cat /sys/class/net/$IFACE/address)
ROL=$(curl -s -m 5 "$MAPPER/sessions" | python3 -c 'import sys,json; s=json.load(sys.stdin)["sessions"].get(sys.argv[1]); print(s["rol"] if s else "sin sesion")' "$MAC" 2>/dev/null)
[ -z "$ROL" ] && ROL="sin sesion"
case "$ROL" in
  Alumno)  PERMITIDOS=" virtual_library learning_platform university_portal " ;;
  Docente) PERMITIDOS=" virtual_library learning_platform university_portal grade_system print_server research_database " ;;
  *)       PERMITIDOS=" " ;;
esac
echo "Host: $(hostname)   MAC: $MAC   Rol de la sesion: $ROL"
printf '%-20s %-15s %-10s %-10s %s\n' SERVICIO DESTINO ESPERADO RESULTADO COINCIDE
for s in virtual_library:10.0.0.40:8001 learning_platform:10.0.0.40:8002 university_portal:10.0.0.40:8003 \
         grade_system:10.0.0.50:8101 student_records:10.0.0.50:8102 research_database:10.0.0.50:8103 \
         print_server:10.0.0.50:8104 network_management:10.0.0.50:8105 admin_panel:10.0.0.50:8480; do
  n=${s%%:*}; r=${s#*:}; ip=${r%:*}; p=${r#*:}
  case "$PERMITIDOS" in *" $n "*) esp=llega ;; *) esp="no llega" ;; esac
  if nc -z -w2 "$ip" "$p" >/dev/null 2>&1; then res=llega; else res="no llega"; fi
  if [ "$esp" = "$res" ]; then ok=OK; else ok=DIFIERE; fi
  printf '%-20s %-15s %-10s %-10s %s\n' "$n" "$ip:$p" "$esp" "$res" "$ok"
done
