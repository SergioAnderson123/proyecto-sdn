from pathlib import Path
from datetime import datetime, timezone

out = Path("pcaps/ATK_8_ssh_brute_force_sample.log")
out.parent.mkdir(exist_ok=True)
# Evento ficticio para practicar análisis de logs; no realiza autenticaciones.
out.write_text(
    f"{datetime.now(timezone.utc).isoformat()} "
    "sshd[12345]: Failed password for labuser from "
    "192.168.201.21 port 43002 ssh2\\n",
    encoding="utf-8"
)
print(f"Log ficticio guardado: {out}")
