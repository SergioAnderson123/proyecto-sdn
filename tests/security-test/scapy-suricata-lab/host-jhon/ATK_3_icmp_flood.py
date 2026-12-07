from pathlib import Path
from scapy.all import Ether, IP, ICMP, wrpcap

out = Path("pcaps/ATK_3_icmp_flood.pcap")
out.parent.mkdir(exist_ok=True)
# Muestra offline limitada; no genera tráfico en la red.
packets = [
    Ether() / IP(src="192.0.2.10", dst="192.168.201.23") / ICMP()
    for _ in range(5)
]
wrpcap(str(out), packets)
print(f"PCAP de muestra limitado guardado: {out}")
