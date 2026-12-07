from pathlib import Path
from scapy.all import Ether, IP, TCP, wrpcap

out = Path("pcaps/ATK_2_tcp_syn_flood.pcap")
out.parent.mkdir(exist_ok=True)
# Muestra offline limitada: no se transmite ni constituye un flood real.
packets = [
    Ether() / IP(src="192.0.2.10", dst="192.168.201.23") /
    TCP(sport=41010 + i, dport=8003, flags="S", seq=1000 + i)
    for i in range(5)
]
wrpcap(str(out), packets)
print(f"PCAP de muestra limitado guardado: {out}")
