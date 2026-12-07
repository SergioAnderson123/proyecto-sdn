from pathlib import Path
from scapy.all import Ether, IP, UDP, Raw, wrpcap

out = Path("pcaps/ATK_5_udp_flood.pcap")
out.parent.mkdir(exist_ok=True)
# Muestra offline limitada; no genera una inundación UDP real.
packets = [
    Ether() / IP(src="192.168.201.22", dst="192.168.201.23") /
    UDP(sport=42000 + i, dport=9999) / Raw(load=b"LAB-UDP-SAMPLE")
    for i in range(5)
]
wrpcap(str(out), packets)
print(f"PCAP de muestra limitado guardado: {out}")
