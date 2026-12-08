#!/bin/bash
# Arranca el tablero de R5 con reinicio automatico si el proceso se cae.
#
# Sigue siendo arranque MANUAL, no un servicio systemd (el tablero se prende para la demo y se apaga con Ctrl+C;
# ver README.md): esto solo evita que una caida a mitad de la demostracion te deje sin tablero sin que te enteres.
#
# Uso, en switch-borde:
#   cd ~/proyecto-sdn && bash apps/tablero/iniciar.sh
#   (Ctrl+C para apagarlo; no reinicia tras un apagado manual)
#
# - Evita procesos duplicados con un LOCK ATOMICO (mkdir, no flock: no esta disponible en todos los entornos
#   de desarrollo, y mkdir da la misma garantia de atomicidad a nivel de sistema de archivos). Se adquiere antes
#   de comprobar o arrancar nada, se mantiene durante toda la vida del guardian, y se libera SIEMPRE al salir
#   (trap EXIT: cubre un apagado normal, Ctrl+C o un error), sin borrar jamas un lock que no sea el propio (se
#   verifica el PID guardado adentro antes de borrarlo).
# - Cada caida, cada reinicio y un apagado manual (incluso si Ctrl+C llega mientras espera para reintentar)
#   quedan registrados con hora, en pantalla Y en el archivo de log.
# - R5_TABLERO_CMD, R5_TABLERO_LOCKDIR, R5_TABLERO_PIDFILE y R5_TABLERO_LOG son para pruebas (ver
#   tests/test_iniciar.sh); no hace falta tocarlos para usarlo normal.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/../.."     # raiz del repo (apps/tablero/../..)

LOCKDIR="${R5_TABLERO_LOCKDIR:-/tmp/r5-tablero.lock.d}"
PIDFILE="${R5_TABLERO_PIDFILE:-/tmp/r5-tablero.pid}"
LOG="${R5_TABLERO_LOG:-/tmp/r5-tablero-reinicios.log}"
CMD="${R5_TABLERO_CMD:-python3 apps/tablero/server.py}"

# mkdir es atomico: o lo crea (y es el unico dueno) o falla si ya existe (ERROR, sin ventana entre comprobar y
# crear). Antes esto se hacia con un pidfile leido-y-despues-escrito, con una ventana real donde dos arranques
# casi simultaneos podian pasar los dos la comprobacion.
if ! mkdir "$LOCKDIR" 2>/dev/null; then
  OCUPADO_POR="$(cat "$LOCKDIR/pid" 2>/dev/null)"
  if [ -n "$OCUPADO_POR" ]; then
    echo "Ya hay un tablero corriendo (PID $OCUPADO_POR). Para pararlo: kill $OCUPADO_POR"
  else
    echo "Ya hay un tablero corriendo (lock ocupado: $LOCKDIR)."
  fi
  echo "(si el proceso ya no existe y esto es un lock huerfano, borralo: rm -rf $LOCKDIR)"
  exit 1
fi
echo $$ > "$LOCKDIR/pid"

liberar_lock() {
  # Solo se borra si el PID de adentro es el nuestro: como mkdir es atomico, en la practica solo nosotros
  # pudimos haberlo creado, pero esta comprobacion evita de raiz borrar el lock de otro proceso por error.
  if [ -d "$LOCKDIR" ] && [ "$(cat "$LOCKDIR/pid" 2>/dev/null)" = "$$" ]; then
    rm -rf "$LOCKDIR"
  fi
  rm -f "$PIDFILE"
}
trap 'liberar_lock' EXIT     # se libera SIEMPRE al salir: salida normal, señal (Ctrl+C) o un error con `set -e`

APAGAR=0
PID=""
REGISTRADO_APAGADO=0

registrar_apagado_manual() {
  [ "$REGISTRADO_APAGADO" -eq 1 ] && return
  REGISTRADO_APAGADO=1
  echo "[$(date '+%F %T')] apagado manual (Ctrl+C); no se reinicia" | tee -a "$LOG"
}
# Un solo trap para INT/TERM que vale sin importar en que momento llegue (esperando al servidor o en el sleep
# del backoff entre reintentos): antes, si Ctrl+C llegaba durante el sleep, el apagado nunca quedaba registrado.
trap 'APAGAR=1; [ -n "$PID" ] && kill "$PID" 2>/dev/null; registrar_apagado_manual' INT TERM

INTENTOS=0
while [ "$APAGAR" -eq 0 ]; do
  INTENTOS=$((INTENTOS + 1))
  echo "[$(date '+%F %T')] arrancando el tablero (intento $INTENTOS)" | tee -a "$LOG"
  $CMD &
  PID=$!
  echo "$PID" > "$PIDFILE"
  wait "$PID"
  CODIGO=$?

  if [ "$APAGAR" -eq 1 ]; then
    break                     # el trap ya registro el apagado manual
  fi
  if [ "$CODIGO" -eq 0 ]; then
    echo "[$(date '+%F %T')] el tablero termino solo sin error (codigo 0); no se reinicia" | tee -a "$LOG"
    break
  fi
  echo "[$(date '+%F %T')] el tablero se cayo (codigo $CODIGO); reiniciando en 2 s (registrado en $LOG)" | tee -a "$LOG"
  sleep 2
done
