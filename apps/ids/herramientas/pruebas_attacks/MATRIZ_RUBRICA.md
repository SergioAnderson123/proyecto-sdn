# Qué prueba cada script, contra la rúbrica (TEL354-2026-2-Rubrica_Ex2.xlsx, hoja "Grupos 2 - 4")

| Script | Regla (`local.rules`) | Criterio de la rúbrica que evidencia |
|---|---|---|
| `icmp_flood.py` | sid 9000004 (ICMP Flood perimetral) | **R5**: "Proporción de tráfico malicioso simulado identificado y bloqueado"; "Tiempo para detectar/mitigar un ataque" |
| `udp_flood.py` | sid 9000005 (UDP Flood perimetral) | **R5**: igual que arriba, con otro protocolo |
| `syn_flood.py --modo scan` | sid 9000002 (Port scan SYN) | **R3**: "Proporción de ataques detectados"; es un ataque encubierto (reconocimiento, no DoS) |
| `syn_flood.py --modo flood` | sid 9000003 (SYN flood) | **R4** (desde h1/h2, único tráfico que su rol deja salir) o **R5** (desde vm-atacante) |
| `ddos_distribuido.py` | sid 9000030 (DDoS SYN distribuido) | **R4/R5**: "Probabilidad de identificación correcta de la fuente" — con origen spoofeado, bloquear por IP ya no basta; es la prueba pensada para mostrar ese límite |
| `escaneos_sigilosos.py` | sid 9000040/9000041/9000042 (FIN/NULL/Xmas) | **R3**: ataques encubiertos que intentan evadir firewalls con estado simple |
| `c2_simulado.py --modo dns` | sid 9000051 (Consulta DNS a dominio C2) | **R3**: "métodos inteligentes para clasificar una sesión/URL/IP como maliciosa" (R5, criterio de implementación) |
| `c2_simulado.py --modo http` | sid 9000011 (Prueba C2 interno, cabecera) | **R3**: ídem, por cabecera HTTP en vez de DNS |
| `eicar_server.py` + `curl` | sid 9000052 (EICAR en el cuerpo HTTP) | **R5**: "Tráfico desde/hacia IPs/URLs maliciosas bloqueado eficazmente" — inspección de contenido (DPI), no solo de cabecera |
| `ssh_brute_force.py` | sid 9000060 (SSH Brute Force) | **R3**: "Proporción de ataques detectados" — detección por tasa de conexiones (fail2ban), sin ver contenido cifrado |
| `http_reconocimiento.py` | sid 9000061/9000062 (HTTP Reconnaissance) | **R3**: ataque encubierto de reconocimiento, análogo al escaneo de puertos pero en capa 7 |
| `directory_traversal.py` | sid 9000063 (Directory Traversal) | **R3/R5**: "métodos inteligentes para clasificar... una URL... como maliciosa" — patrón en la URI |
| `http_exploit_attempts.py` | sid 9000064/9000065 (SQLi/XSS genérico) | **R3/R5**: ídem, patrones de explotación web |
| `slowloris.py` | sid 9000066 (Slowloris, heurística) | **R4**: "Proporción de tráfico malicioso... identificado" — DoS de aplicación, no volumétrico; distinto del SYN flood |
| `http_flood.py --modo get/post` | sid 9000067/9000068 (HTTP GET/POST Flood) | **R4**: "tráfico hacia un servidor se dispara" — flood de capa 7 con conexiones completas, que el SYN flood (sid 9000003) no cubre |
| `tls_sni.py` | sid 9000050 (TLS SNI a dominio C2) | **R3**: igual que `c2_simulado.py` pero por el metadato de TLS (SNI), sin descifrar nada |
| `blacklist_destino.py` | sid 9000053/9000054 (C9, lista negra de destino) | **R5**: "Configuración de reglas, filtros o listas negras para IPs/URLs maliciosas" (criterio de implementación, 10%) — bloqueo preventivo por `IPV4_DST`, no por el atacante |
| `MAX_BLOQUEOS` (integrador.py, sin script propio) | no aplica (defensa, no ataque) | **R5**: "Escalabilidad con consideraciones de costo" — presupuesto de TCAM ante un DDoS con muchas IPs de origen falsificadas |

Para cada corrida, el panel de alertas (`apps/ids/herramientas/alertas_filtradas.sh`) o el War Room muestran el
`sid`, el origen, el destino y la severidad: esa captura es la evidencia que pide el R0 ("Plan de pruebas...
con los resultados y evidencias claramente indicados").

Lo que la arquitectura NO deja probar con tráfico real de usuario (ICMP/UDP/escaneo desde h1/h2, por R1/R2) está
explicado en `README.md`, sección "Qué NO funciona por R1/R2": conviene mostrarlo igual en la presentación como
evidencia de que R1/R2 funcionan, no como una prueba faltante de R4.
