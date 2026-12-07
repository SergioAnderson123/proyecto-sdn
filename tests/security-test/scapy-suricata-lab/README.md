# Scapy + Suricata: muestras offline de laboratorio

Los scripts generan PCAPs locales para analizar con Suricata. No transmiten
paquetes ni ejecutan floods, spoofing o intentos de autenticación.

## Requisitos
- Python 3.9+
- Scapy (`pip install -r requirements.txt`)
- Suricata instalado para analizar los PCAP

## Ejecución
Desde esta carpeta:

```bash
python -m venv .venv
source .venv/bin/activate       # Linux
# .venv\\Scripts\\activate    # Windows PowerShell
python -m pip install -r requirements.txt

python host-jhon/ATK_1_http_reconnaissance.py
python host-jhon/ATK_2_tcp_syn_flood.py
python host-jhon/ATK_3_icmp_flood.py
python host-alice/ATK_4_arp_spoofing.py
python host-alice/ATK_5_udp_flood.py
python host-bob/ATK_6_directory_traversal.py
python host-bob/ATK_7_http_exploit_attempts.py
python host-bob/ATK_8_ssh_brute_force.py
```

Los PCAP se guardan en `pcaps/`. Analiza uno con:

```bash
mkdir -p logs
suricata -r pcaps/ATK_6_directory_traversal.pcap -l logs
```

Consulta `logs/fast.log` y `logs/eve.json`.

## Alcance
Los archivos de flood contienen únicamente una muestra pequeña y limitada de
paquetes en un PCAP offline; no generan una inundación de red. ARP utiliza
tráfico de muestra que no suplanta una identidad real. SSH crea un registro
ficticio para practicar la revisión de eventos: no realiza autenticaciones.
Los PCAP mínimos no garantizan alertas: las reglas deben estar configuradas
y Suricata debe poder reconstruir el flujo correspondiente.
