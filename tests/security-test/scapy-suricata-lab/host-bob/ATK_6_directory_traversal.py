from pathlib import Path
from scapy.all import Ether, IP, TCP, Raw, wrpcap

out = Path("pcaps/ATK_6_directory_traversal.pcap")
out.parent.mkdir(exist_ok=True)
# URI de prueba para inspección offline; no se envía al servidor.
request = (b"GET /lab/../test HTTP/1.1\\r\\n"
           b"Host: 192.168.201.23\\r\\n"
           b"User-Agent: Scapy-Lab-Test\\r\\n\\r\\n")
packet = (Ether() / IP(src="192.168.201.21", dst="192.168.201.23") /
          TCP(sport=43000, dport=8003, flags="PA", seq=1, ack=1) /
          Raw(load=request))
wrpcap(str(out), [packet])
print(f"PCAP guardado: {out}")
