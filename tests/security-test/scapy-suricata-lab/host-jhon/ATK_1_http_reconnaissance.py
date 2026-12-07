from pathlib import Path
from scapy.all import Ether, IP, TCP, Raw, wrpcap

out = Path("pcaps/ATK_1_http_reconnaissance.pcap")
out.parent.mkdir(exist_ok=True)
request = (b"GET / HTTP/1.1\\r\\nHost: 192.168.201.23\\r\\n"
           b"User-Agent: Scapy-Lab-Test\\r\\nConnection: close\\r\\n\\r\\n")
packet = (Ether() / IP(src="192.0.2.10", dst="192.168.201.23") /
          TCP(sport=41000, dport=8003, flags="PA", seq=1, ack=1) /
          Raw(load=request))
wrpcap(str(out), [packet])
print(f"PCAP guardado: {out}")
