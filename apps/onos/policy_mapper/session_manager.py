"""
session_manager.py
Gestor de sesiones activas en memoria para la arquitectura SDN Zero Trust.
Mantiene el anclaje físico (DPID, Puerto) y el ID de flujo en la TCAM de OVS.
"""

from dataclasses import dataclass, field
import json
import os
import stat
import tempfile
import uuid
from typing import Dict, List, Optional


@dataclass
class ActiveSession:
    username: str
    mac: str
    dpid: str
    port: str
    vlan: int
    rol: str
    flow_id: Optional[str] = None
    metodo: str = "802.1X"       # "802.1X" (RADIUS) o "Portal" (usuario y contraseña)
    expira: Optional[float] = None   # instante (time.time()) en que vence; None = no vence
    base: Optional["ActiveSession"] = None   # ascenso por el portal: la sesion 802.1X del equipo que esta reemplaza (se restaura al cerrar o vencer)
    excepcion_flow_ids: List[str] = field(default_factory=list)   # flujos de excepciones.py (panel de administracion) de esta sesion

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)


class SessionManager:

    def __init__(self, state_path: Optional[str] = None):
        # Índice por MAC física del host: mac -> ActiveSession
        self._sessions_by_mac: Dict[str, ActiveSession] = {}
        # Índice por ubicación física del conmutador: "dpid:port" -> ActiveSession
        self._sessions_by_port: Dict[str, ActiveSession] = {}
        self._sessions_by_user: Dict[str, ActiveSession] = {}
        self._state_path = state_path

    @staticmethod
    def _a_dict(s: ActiveSession) -> dict:
        return {
            "username": s.username, "mac": s.mac, "dpid": s.dpid, "port": s.port,
            "vlan": s.vlan, "rol": s.rol, "flow_id": s.flow_id, "metodo": s.metodo,
            "expira": s.expira, "base": SessionManager._a_dict(s.base) if s.base else None,
            "excepcion_flow_ids": list(s.excepcion_flow_ids),
            "session_id": s.session_id,
        }

    @staticmethod
    def _desde_dict(d: dict) -> ActiveSession:
        base = SessionManager._desde_dict(d["base"]) if d.get("base") else None
        return ActiveSession(
            username=str(d["username"]), mac=str(d["mac"]).lower(), dpid=str(d["dpid"]),
            port=str(d["port"]), vlan=int(d["vlan"]), rol=str(d["rol"]),
            flow_id=str(d["flow_id"]) if d.get("flow_id") is not None else None,
            metodo=str(d.get("metodo", "802.1X")),
            session_id=str(d.get("session_id") or uuid.uuid4().hex),
            expira=float(d["expira"]) if d.get("expira") is not None else None,
            base=base, excepcion_flow_ids=[str(x) for x in d.get("excepcion_flow_ids", [])],
        )

    def snapshot(self) -> dict:
        return {"version": 1, "sessions": [self._a_dict(s) for s in self._sessions_by_mac.values()]}

    def save_snapshot(self) -> None:
        """Persistencia opcional y atómica para recuperar sesiones tras reiniciar el mapper."""
        if not self._state_path:
            return
        directory = os.path.dirname(self._state_path)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        fd, temporary = tempfile.mkstemp(prefix=".sessions-", dir=directory, text=True)
        try:
            if hasattr(os, "fchmod"):           # POSIX; en Windows (solo desarrollo) no existe y los permisos de archivo no aplican igual
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.snapshot(), f, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self._state_path)
            os.chmod(self._state_path, 0o600)
            if os.name == "posix":   # fsync del directorio: durabilidad del rename, truco solo de POSIX
                directory_fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def load_snapshot(self) -> list:
        if not self._state_path:
            raise RuntimeError("SESSION_STATE_FILE no configurado")
        if os.path.islink(self._state_path):
            raise ValueError("El respaldo de sesiones no puede ser un enlace simbólico")
        if os.name == "posix":    # en Windows (solo desarrollo) no hay permisos POSIX que comprobar
            mode = stat.S_IMODE(os.stat(self._state_path).st_mode)
            if mode & 0o077:
                raise PermissionError("El respaldo de sesiones debe tener permisos 0600")
        with open(self._state_path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("version") != 1 or not isinstance(data.get("sessions"), list):
            raise ValueError("Formato de respaldo de sesiones no reconocido")
        return [self._desde_dict(item) for item in data["sessions"]]

    def replace_all(self, sessions: list) -> None:
        self._sessions_by_mac.clear()
        self._sessions_by_port.clear()
        self._sessions_by_user.clear()
        for session in sessions:
            self.register_session(session, persist=False)
        self.save_snapshot()

    def vencidas(self, ahora: float) -> list:
        """Sesiones cuyo plazo ya pasó."""
        return [s for s in list(self._sessions_by_mac.values()) if s.expira is not None and s.expira <= ahora]

    def get_by_mac(self, mac: str) -> Optional[ActiveSession]:
        return self._sessions_by_mac.get(mac.lower())

    def get_by_username(self, username: str) -> Optional[ActiveSession]:
        return self._sessions_by_user.get(username.lower())

    def get_by_port(self, dpid: str, port: str) -> Optional[ActiveSession]:
        key = f"{dpid}:{port}"
        return self._sessions_by_port.get(key)

    def register_session(self, session: ActiveSession, persist: bool = True) -> None:
        mac = session.mac.lower()
        port_key = f"{session.dpid}:{session.port}"

        self._sessions_by_mac[mac] = session
        self._sessions_by_port[port_key] = session
        self._sessions_by_user[session.username.lower()] = session
        if persist:
            self.save_snapshot()

    def remove_session(self, mac: str) -> Optional[ActiveSession]:
        mac = mac.lower()
        session = self._sessions_by_mac.pop(mac, None)
        if session:
            port_key = f"{session.dpid}:{session.port}"
            self._sessions_by_port.pop(port_key, None)
            # solo si sigue siendo la misma sesión (una más nueva del mismo usuario ya pudo haber pisado el índice)
            if self._sessions_by_user.get(session.username.lower()) is session:
                self._sessions_by_user.pop(session.username.lower(), None)
            self.save_snapshot()
        return session

    def is_spoofing(self, mac: str, dpid: str, port: str) -> bool:
        """Verifica si la MAC ya cuenta con una sesión en otra boca física."""
        session = self.get_by_mac(mac)
        if not session:
            return False
        return session.dpid != dpid or str(session.port) != str(port)


# Instancia única singleton para la aplicación
session_store = SessionManager(os.getenv("SESSION_STATE_FILE"))
