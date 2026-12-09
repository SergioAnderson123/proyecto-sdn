"""permisos.py: la única parte del panel que CAMBIA algo: los permisos por usuario (excepciones) del Policy Mapper.

El panel no decide ni guarda nada: pasa al mapper el usuario y la clave del login (`/panel/login`), le devuelve al navegador el token que el mapper da y reenvía con ese token
las altas y bajas (`/panel/excepciones`). Quien autoriza es el mapper (grupo LDAP superadmin) y, además, `panel.py` solo atiende estas rutas a la conexión que viene del equipo
superadmin (`datos.decidir_acceso(..., "editar")`): el túnel local sigue siendo de solo lectura. La clave no se guarda ni se escribe en la bitácora."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

USUARIO_VALIDO = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._@-]{0,63}$")
FECHA_VALIDA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def llamar_json(metodo: str, url: str, cuerpo=None, token: str = "", timeout: float = 8.0):
    """(código HTTP, dict). Un mapper que no contesta es 502; nunca lanza."""
    cab = {"Accept": "application/json"}
    datos = None
    if cuerpo is not None:
        datos = json.dumps(cuerpo).encode("utf-8")
        cab["Content-Type"] = "application/json"
    if token:
        cab["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=datos, method=metodo, headers=cab), timeout=timeout) as r:
            return r.status, json.loads(r.read(1_000_000).decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read(100_000).decode("utf-8")).get("detail")
        except (OSError, ValueError, AttributeError):
            detalle = None
        return e.code, {"error": detalle if isinstance(detalle, str) else f"el Policy Mapper respondió HTTP {e.code}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 502, {"error": f"no se pudo hablar con el Policy Mapper ({type(e).__name__})"}


class Permisos:
    def __init__(self, mapper: str, llamar=llamar_json):
        self.mapper, self.llamar = mapper.rstrip("/"), llamar

    def _roles(self, metodo: str, que: str, q: dict, cuerpo: dict, token: str):
        """Roles propios, cuentas del portal y equipos con certificado: el mapper valida y aplica."""
        permitido = {"roles": ("GET", "POST", "DELETE"), "cuentas": ("POST", "DELETE"), "equipos": ("POST",), "rolesbase": ("POST", "DELETE")}
        if metodo not in permitido[que]:
            return 404, {"error": "no existe"}
        if not token:
            return 401, {"error": "inicie sesión para hacer cambios"}
        if metodo == "GET":
            return self.llamar("GET", f"{self.mapper}/panel/roles", None, token)
        clave_nombre = "nombre" if que in ("roles", "rolesbase") else "usuario"
        nombre = (q if metodo == "DELETE" else cuerpo).get(clave_nombre)
        if not (isinstance(nombre, str) and USUARIO_VALIDO.match(nombre)):
            return 400, {"error": f"{clave_nombre} no válido"}
        destino = f"{self.mapper}/panel/{'roles-base' if que == 'rolesbase' else que}/{urllib.parse.quote(nombre, safe='')}"
        if metodo == "DELETE":
            return self.llamar("DELETE", destino, None, token)
        if que == "rolesbase":
            servicios = cuerpo.get("servicios")
            if not (isinstance(servicios, list) and all(isinstance(v, str) for v in servicios)):
                return 400, {"error": "lista de servicios no válida"}
            return self.llamar("POST", destino, {"servicios": servicios, "acceso": []}, token)
        if que == "roles":
            servicios, acceso = cuerpo.get("servicios"), cuerpo.get("acceso")
            if not all(isinstance(x, list) and x and all(isinstance(v, str) for v in x) for x in (servicios, acceso)):
                return 400, {"error": "elija servicios y forma de acceso"}
            return self.llamar("POST", destino, {"servicios": servicios, "acceso": acceso}, token)
        rol = cuerpo.get("rol")
        if not (isinstance(rol, str) and USUARIO_VALIDO.match(rol)):
            return 400, {"error": "elija el rol"}
        if que == "equipos":
            return self.llamar("POST", destino, {"rol": rol}, token)
        clave = cuerpo.get("clave")
        if not (isinstance(clave, str) and 8 <= len(clave) <= 64):
            return 400, {"error": "la contraseña debe tener de 8 a 64 caracteres"}
        return self.llamar("POST", f"{self.mapper}/panel/cuentas", {"usuario": nombre, "clave": clave, "rol": rol}, token)

    def efectiva(self):
        """Roles y matriz tal como los aplica el mapper ahora (sin token: es solo lectura), o None si no contesta."""
        codigo, d = self.llamar("GET", f"{self.mapper}/policy/efectiva", None, "")
        return d if codigo == 200 and isinstance(d.get("roles"), list) and isinstance(d.get("matriz"), dict) else None

    def esperados(self, dpid: str):
        """Flujos (formato ONOS) que el mapper instalaría en ese switch con la política de ahora, o None si no contesta."""
        codigo, d = self.llamar("GET", f"{self.mapper}/policy/esperados/{urllib.parse.quote(dpid, safe=':')}", None, "")
        return d["flujos"] if codigo == 200 and isinstance(d.get("flujos"), list) else None

    def por_rol(self):
        """{rol: flujos de su tabla} como los instala un switch de acceso, o None."""
        codigo, d = self.llamar("GET", f"{self.mapper}/policy/por-rol", None, "")
        return d["roles"] if codigo == 200 and isinstance(d.get("roles"), dict) else None

    def atender(self, metodo: str, ruta: str, q: dict, cuerpo: dict, token: str):
        """(código, dict) de las rutas /api/admin/*."""
        if ruta == "/api/admin/login" and metodo == "POST":
            usuario, clave = cuerpo.get("usuario"), cuerpo.get("clave")
            if not (isinstance(usuario, str) and USUARIO_VALIDO.match(usuario) and isinstance(clave, str) and 0 < len(clave) <= 256):
                return 400, {"error": "escriba usuario y contraseña"}
            return self.llamar("POST", f"{self.mapper}/panel/login", {"usuario": usuario, "clave": clave})
        if ruta == "/api/admin/logout" and metodo == "POST":
            return self.llamar("POST", f"{self.mapper}/panel/logout", None, token)
        if ruta in ("/api/admin/roles", "/api/admin/cuentas", "/api/admin/equipos", "/api/admin/rolesbase"):
            return self._roles(metodo, ruta.rsplit("/", 1)[1], q, cuerpo, token)
        if ruta != "/api/admin/excepciones" or metodo not in ("GET", "POST", "DELETE"):
            return 404, {"error": "no existe"}
        if not token:
            return 401, {"error": "inicie sesión para cambiar permisos"}
        if metodo == "GET":
            return self.llamar("GET", f"{self.mapper}/panel/excepciones", None, token)
        usuario = (cuerpo if metodo == "POST" else q).get("usuario")
        if not (isinstance(usuario, str) and USUARIO_VALIDO.match(usuario)):
            return 400, {"error": "usuario no válido"}
        destino = f"{self.mapper}/panel/excepciones/{urllib.parse.quote(usuario, safe='')}"
        if metodo == "DELETE":
            return self.llamar("DELETE", destino, None, token)
        servicios, motivo, hasta = cuerpo.get("servicios"), cuerpo.get("motivo"), cuerpo.get("hasta") or None
        if not (isinstance(servicios, list) and servicios and all(isinstance(s, str) for s in servicios)):
            return 400, {"error": "elija al menos un servicio"}
        if not (isinstance(motivo, str) and motivo.strip()):
            return 400, {"error": "escriba el motivo"}
        if hasta is not None and not (isinstance(hasta, str) and FECHA_VALIDA.match(hasta)):
            return 400, {"error": "fecha no válida"}
        return self.llamar("POST", destino, {"servicios": servicios, "motivo": motivo.strip(), "hasta": hasta}, token)
