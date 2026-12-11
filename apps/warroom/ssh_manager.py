"""Ejecucion remota por SSH para el War Room, SIN dependencias (subprocess + el cliente `ssh` del sistema, igual
que apps/tablero y apps/ids/herramientas; no hace falta asyncssh). Dos cosas:

  1. Remoto: correr un comando y esperar el resultado, o comprobar si una VM responde (para el estado UP/DOWN).
  2. Ataque: lanzar un ataque en una VM origen, ir leyendo su salida linea por linea (para la consola en vivo) y,
     sobre todo, PODER MATARLO al instante (STOP) con pkill en la VM origen.

Autenticacion SSH: por llave (inventory.ssh.llave_privada) o por contrasena (sshpass + R5_PASS), como el resto de
R5. El `sudo` remoto (nmap/hping3 lo necesitan) se alimenta con R5_PASS por stdin (sudo -S), nunca por argumento:
la contrasena no queda en `ps` ni en los logs.
"""
import os
import shlex
import shutil
import subprocess
import threading

import attacks


class Remoto:
    def __init__(self, inv):
        ssh = inv.get("ssh", {})
        self.usuario = ssh.get("usuario", "ubuntu")
        llave = ssh.get("llave_privada")
        self.llave = os.path.expanduser(llave) if llave else None
        self.clave = os.environ.get("R5_PASS", "")        # para el sudo remoto (y para sshpass si no hay llave)
        self.sshpass = shutil.which("sshpass") if not self.llave else None

    def _base(self, ip):
        cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",
               "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2"]
        if self.llave:
            cmd += ["-i", self.llave]
        cmd += [f"{self.usuario}@{ip}"]
        if self.sshpass and not self.llave:
            return ["sshpass", "-e"] + cmd
        return cmd

    def _entorno(self):
        env = dict(os.environ)
        if self.sshpass and not self.llave:
            env["SSHPASS"] = self.clave
        return env

    def _raiz(self, remoto):
        """Envuelve el comando remoto en sudo -S (la contrasena va por stdin). Si el comando ya trae su propio sudo,
        envolverlo igual es inocuo (dentro ya somos root)."""
        return f"sudo -S -p '' bash -c {shlex.quote(remoto)}"

    def correr(self, ip, remoto, timeout=20, como_raiz=False):
        """Ejecuta `remoto` en `ip` y devuelve (rc, salida). como_raiz lo pasa por sudo -S con R5_PASS."""
        cmd = self._base(ip) + [self._raiz(remoto) if como_raiz else remoto]
        try:
            p = subprocess.run(cmd, input=(self.clave + "\n") if como_raiz else None,
                               capture_output=True, text=True, timeout=timeout, env=self._entorno())
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, str(e)
        return p.returncode, (p.stdout + p.stderr)

    def escribir(self, ip, ruta, contenido, timeout=20):
        """Copia `contenido` a `ruta` en la VM (por stdin, sin scp). Devuelve (rc, salida)."""
        carpeta = ruta.rsplit("/", 1)[0]
        cmd = self._base(ip) + [f"mkdir -p {shlex.quote(carpeta)} && cat > {shlex.quote(ruta)}"]
        try:
            p = subprocess.run(cmd, input=contenido, capture_output=True, text=True, encoding="utf-8",
                               timeout=timeout, env=self._entorno())
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, str(e)
        return p.returncode, (p.stdout + p.stderr)

    def abrir(self, ip, remoto, como_raiz=False):
        """Lanza `remoto` en `ip` y devuelve el Popen para leer su salida linea por linea."""
        cmd = self._base(ip) + [self._raiz(remoto) if como_raiz else remoto]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1, env=self._entorno())
        if como_raiz:
            proc.stdin.write(self.clave + "\n")
        proc.stdin.close()
        return proc

    def vivo(self, ip, timeout=8):
        """True si la VM responde por SSH (para el estado UP/DOWN del nodo). Nunca lanza: un fallo es DOWN."""
        if not ip:
            return False
        rc, out = self.correr(ip, "echo OK", timeout=timeout)
        return rc == 0 and "OK" in (out or "")


class Ataque:
    """Un ataque en curso en una VM origen. Lee su salida en un hilo (llamando a `on_line`) y se puede matar."""

    def __init__(self, remoto, ip_origen, perfil, destino):
        self.remoto = remoto
        self.ip_origen = ip_origen
        self.perfil = perfil
        self.destino = destino
        self.proc = None
        self._hilo = None
        self.vivo = False

    def iniciar(self, on_line, on_fin):
        """Lanza el ataque y arranca el hilo lector. on_line(texto) por cada linea; on_fin() al terminar."""
        remoto = self.remoto._raiz(attacks.comando(self.perfil, self.destino))
        cmd = self.remoto._base(self.ip_origen) + [remoto]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1, env=self.remoto._entorno())
        self.proc.stdin.write(self.remoto.clave + "\n")       # contrasena para el sudo remoto
        self.proc.stdin.flush()
        self.proc.stdin.close()
        self.vivo = True
        on_line(f"$ {attacks.comando(self.perfil, self.destino)}")

        def leer():
            try:
                for linea in self.proc.stdout:
                    on_line(linea.rstrip("\n"))
            except (OSError, ValueError):
                pass
            self.proc.wait()
            self.vivo = False
            on_fin()

        self._hilo = threading.Thread(target=leer, daemon=True)
        self._hilo.start()

    def detener(self):
        """STOP: mata el proceso del ataque en la VM origen (pkill del patron del perfil) y corta el canal local."""
        patron = attacks.patron(self.perfil)
        self.remoto.correr(self.ip_origen, f"pkill -f {shlex.quote(patron)}", timeout=10, como_raiz=True)
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.vivo = False
