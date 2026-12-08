#!/bin/bash
# Prueba reproducible de apps/tablero/iniciar.sh, SIN tocar ninguna VM ni levantar el tablero real: reemplaza el
# servidor por scripts falsos (via R5_TABLERO_CMD). Comprueba:
#   1. que se reinicia automaticamente tras cada fallo (nunca llega a la 3.a vuelta si no se reinicia solo)
#   2. que cada reinicio queda registrado en el log
#   3. CONCURRENCIA: dos guardianes lanzados casi a la vez -> el servidor arranca UNA sola vez (lock atomico,
#      sin la ventana de "comprobar y despues escribir" que tenia el pidfile)
#   4. que el lock se limpia al terminar (ni queda huerfano, ni se borra el de otro mientras sigue en pie)
#
# Uso: bash apps/tablero/tests/test_iniciar.sh
set -u
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(cd "$AQUI/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'kill "${WRAPPER_PID:-}" "${PIDA:-}" "${PIDB:-}" 2>/dev/null; rm -rf "$TMP"' EXIT

FALLAS=0

# ---------------------------------------------------------------- 1) reinicio automatico tras fallos
CONTADOR="$TMP/contador"
echo 0 > "$CONTADOR"
cat > "$TMP/falso_servidor.sh" <<'EOF'
#!/bin/bash
CONTADOR="$1"
n=$(cat "$CONTADOR"); n=$((n + 1)); echo "$n" > "$CONTADOR"
if [ "$n" -le 2 ]; then
  echo "falso servidor: fallo simulado #$n"
  exit 1
fi
echo "falso servidor: arriba (simula serve_forever)"
sleep 30
EOF
chmod +x "$TMP/falso_servidor.sh"

export R5_TABLERO_CMD="$TMP/falso_servidor.sh $CONTADOR"
export R5_TABLERO_LOCKDIR="$TMP/lock1.d"
export R5_TABLERO_PIDFILE="$TMP/pid1"
export R5_TABLERO_LOG="$TMP/reinicios1.log"

bash "$RAIZ/apps/tablero/iniciar.sh" &
WRAPPER_PID=$!   # el PID real de iniciar.sh (sin subshell de por medio): kill le llega directo a su trap

for _ in $(seq 1 50); do
  [ "$(cat "$CONTADOR" 2>/dev/null || echo 0)" -ge 3 ] && break
  sleep 0.2
done
N=$(cat "$CONTADOR")
if [ "$N" -eq 3 ]; then
  echo "[OK] se reinicio automaticamente tras los 2 fallos simulados (3 intentos en total)"
else
  echo "[FALLA] se esperaban 3 intentos (2 fallos + 1 arriba), hubo $N"; FALLAS=1
fi

sleep 0.3   # darle tiempo a iniciar.sh a escribir el lock del 3.er intento (el que queda "arriba")
if ( cd "$RAIZ" && bash apps/tablero/iniciar.sh ); then
  echo "[FALLA] un segundo arranque no deberia tener exito mientras el primero sigue corriendo"; FALLAS=1
else
  echo "[OK] un segundo arranque secuencial se nego (lock ocupado: evita procesos duplicados)"
fi

if grep -q "reiniciando" "$R5_TABLERO_LOG" 2>/dev/null; then
  echo "[OK] el reinicio quedo registrado en el log"
else
  echo "[FALLA] el log de reinicios no registro ningun reinicio"; FALLAS=1
fi

kill "$WRAPPER_PID" 2>/dev/null
wait "$WRAPPER_PID" 2>/dev/null
sleep 0.2
if [ -d "$R5_TABLERO_LOCKDIR" ]; then
  echo "[FALLA] el lock no se limpio tras apagar el guardian"; FALLAS=1
else
  echo "[OK] el lock se limpio al apagar el guardian"
fi

# ---------------------------------------------------------------- 2) concurrencia: dos guardianes a la vez
CONTADOR2="$TMP/contador2"
echo 0 > "$CONTADOR2"
cat > "$TMP/falso_servidor_simple.sh" <<'EOF'
#!/bin/bash
CONTADOR="$1"
n=$(cat "$CONTADOR"); n=$((n + 1)); echo "$n" > "$CONTADOR"
sleep 5
EOF
chmod +x "$TMP/falso_servidor_simple.sh"

export R5_TABLERO_CMD="$TMP/falso_servidor_simple.sh $CONTADOR2"
export R5_TABLERO_LOCKDIR="$TMP/lock2.d"
export R5_TABLERO_PIDFILE="$TMP/pid2"
export R5_TABLERO_LOG="$TMP/reinicios2.log"

( cd "$RAIZ" && bash apps/tablero/iniciar.sh >"$TMP/salida_a.txt" 2>&1; echo $? > "$TMP/codigo_a" ) &
PIDA=$!
( cd "$RAIZ" && bash apps/tablero/iniciar.sh >"$TMP/salida_b.txt" 2>&1; echo $? > "$TMP/codigo_b" ) &
PIDB=$!

sleep 1   # tiempo de sobra: el perdedor de la carrera por el lock termina casi al instante

N2=$(cat "$CONTADOR2" 2>/dev/null || echo 0)
if [ "$N2" -eq 1 ]; then
  echo "[OK] con dos guardianes casi simultaneos, el servidor arranco UNA sola vez"
else
  echo "[FALLA] se esperaba que el servidor arrancara exactamente 1 vez con dos guardianes a la vez, arranco $N2"; FALLAS=1
fi

PERDEDORES=0
[ "$(cat "$TMP/codigo_a" 2>/dev/null)" = "1" ] && PERDEDORES=$((PERDEDORES + 1))
[ "$(cat "$TMP/codigo_b" 2>/dev/null)" = "1" ] && PERDEDORES=$((PERDEDORES + 1))
if [ "$PERDEDORES" -eq 1 ]; then
  echo "[OK] exactamente uno de los dos guardianes perdio la carrera por el lock (exit 1)"
else
  echo "[FALLA] se esperaba exactamente 1 perdedor (exit 1), hubo $PERDEDORES"; FALLAS=1
fi

if [ -d "$R5_TABLERO_LOCKDIR" ]; then
  echo "[OK] el lock del ganador sigue en pie mientras su servidor sigue corriendo"
else
  echo "[FALLA] el lock deberia existir mientras el guardian ganador sigue arriba"; FALLAS=1
fi

# Matar PIDA/PIDB mata los subshells de prueba (( ... ) &), no necesariamente a iniciar.sh de adentro: el PID
# que de verdad importa es el que iniciar.sh escribio en su propio lock al ganar la carrera.
GANADOR_PID="$(cat "$R5_TABLERO_LOCKDIR/pid" 2>/dev/null)"
[ -n "$GANADOR_PID" ] && kill "$GANADOR_PID" 2>/dev/null
kill "$PIDA" "$PIDB" 2>/dev/null
wait "$PIDA" "$PIDB" 2>/dev/null
sleep 0.3
if [ -d "$R5_TABLERO_LOCKDIR" ]; then
  echo "[FALLA] el lock del ganador no se limpio al terminar"; FALLAS=1
else
  echo "[OK] el lock se limpio al terminar el guardian ganador (no quedo huerfano)"
fi

if [ "$FALLAS" -eq 0 ]; then
  echo "RESUMEN: iniciar.sh PASA (reinicio automatico, lock atomico sin duplicados y limpieza correcta)"
else
  echo "RESUMEN: iniciar.sh tiene FALLAS"
fi
exit $FALLAS
