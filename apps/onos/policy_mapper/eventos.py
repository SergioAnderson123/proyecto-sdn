"""eventos.py - bitácora en memoria de los accesos que decide el Policy Mapper (la lee el panel de accesos vía GET /events).

Guarda los últimos MAX eventos: admitido, rechazado, conflicto (MAC/usuario duplicado), logout, revocado (R5) y
acceso_servicios (R2: qué servicios críticos puede y no puede alcanzar la identidad admitida, trazabilidad que los
contadores OpenFlow de la tabla de rol no dan por sí solos), cada uno con el usuario, la MAC, el puerto y el motivo.
No persiste: se reinicia con el mapper, igual que el gestor de sesiones.
"""
import time
from collections import deque
from typing import List, Optional

MAX = 200
TIPOS = ("admitido", "rechazado", "conflicto", "logout", "revocado", "acceso_servicios")
_eventos: deque = deque(maxlen=MAX)


def registrar(tipo: str, usuario: str = "", mac: str = "", dpid: str = "", port: str = "", detalle: str = "",
              rol: str = "", vlan: Optional[int] = None) -> dict:
    assert tipo in TIPOS, tipo
    ev = {"t": time.time(), "tipo": tipo, "usuario": usuario, "mac": (mac or "").lower(), "dpid": dpid,
          "port": str(port) if port != "" else "", "detalle": detalle, "rol": rol, "vlan": vlan}
    _eventos.append(ev)
    return ev


def listar(limite: int = 50) -> List[dict]:
    """Los más recientes primero."""
    return list(_eventos)[::-1][:max(1, limite)]


def limpiar() -> None:
    _eventos.clear()
