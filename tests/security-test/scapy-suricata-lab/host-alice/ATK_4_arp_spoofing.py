from pathlib import Path
from scapy.all import Ether, ARP, wrpcap

out = Path("pcaps/ATK_4_arp_spoofing.pcap")
out.parent.mkdir(exist_ok=True)
# Muestra ARP aislada para inspección; no suplanta una identidad real.
packet = (Ether(dst="ff:ff:ff:ff:ff:ff") /
          ARP(op=1, hwsrc="02:00:00:00:00:22",
              psrc="192.168.201.22", pdst="192.168.201.23"))
wrpcap(str(out), [packet])
print(f"PCAP de muestra guardado: {out}")
