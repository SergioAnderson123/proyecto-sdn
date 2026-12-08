#!/usr/bin/env bash
set -Eeuo pipefail

repo=/home/ubuntu/proyecto-sdn-redesign
cd "$repo"
test "$(git branch --show-current)" = "redesign/arch-v2" || {
  echo "Abortado: el clon no está en redesign/arch-v2." >&2
  exit 2
}
git diff --quiet && git diff --cached --quiet || {
  echo "Abortado: hay cambios versionados locales; no se sobrescribieron." >&2
  exit 2
}

git pull --ff-only origin redesign/arch-v2
sudo -v

# Captura las sesiones del mapper activo y comprueba cada flow_id en ONOS.
sudo python3 "$repo/infra/ctrl/backup_mapper_sessions.py"

# Recrea solo el mapper para cargar el código y el volumen de persistencia.
cd "$repo/infra/ctrl"
sudo docker compose up -d policy_mapper
cd "$repo"

# Espera al mapper y exige igualdad exacta MAC/flow_id frente al snapshot.
for attempt in $(seq 1 30); do
  if sudo python3 - <<'PY'
import json
import urllib.request

with open("/var/lib/sdn-policy-mapper/sessions.json", encoding="utf-8") as f:
    saved = json.load(f)
with urllib.request.urlopen("http://127.0.0.1:5000/sessions", timeout=2) as r:
    live = json.load(r)["sessions"]
expected = {s["mac"].lower(): str(s["flow_id"]) for s in saved["sessions"]}
actual = {mac.lower(): str(s["flow_id"]) for mac, s in live.items()}
assert expected == actual, f"Sesiones distintas: snapshot={len(expected)}, mapper={len(actual)}"
print(f"OK: {len(actual)} sesiones restauradas; MAC y flow_id coinciden.")
PY
  then
    sudo docker logs --since 3m policy_mapper 2>&1 | grep -F "[R1 SESIONES]" | tail -n 1 || true
    exit 0
  fi
  sleep 2
done

echo "ERROR: no se confirmó la restauración. No borres flujos ni elimines /var/lib/sdn-policy-mapper/sessions.json." >&2
sudo docker logs --tail 80 policy_mapper >&2 || true
exit 1
