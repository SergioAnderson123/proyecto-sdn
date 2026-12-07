# **Plan de pruebas de seguridad con Scapy y Suricata**

## **1. Distribución de escenarios**

Se utilizarán tres equipos como fuentes de tráfico de prueba:

- **host-jhon:** usuario externo, conectado desde fuera de la red universitaria.
- **host-alice:** usuario interno, conectado a través de `sw-acc-2`.
- **host-bob:** usuario interno, conectado a través de `sw-acc-1`.

| Máquina | Hostname | Dirección IP | Puerto | Comando SSH | Descripción |
| --- | --- | --- | --- | --- | --- |
| h1-profesor | host-bob | 192.168.201.21 | 5821 | `ssh -p 5821 ubuntu@10.20.11.14` | Host de profesor |
| h2-alumno | host-alice | 192.168.201.22 | 5822 | `ssh -p 5822 ubuntu@10.20.11.14` | Host de alumno |
| server | server | 192.168.201.23 | 5823 | `ssh -p 5823 ubuntu@10.20.11.14` | Servidor de recursos (portal cautivo previsto aquí) |
| vm-atacante | host-jhon | Sin red de gestión (ens3: IP pública por DHCP) | 5824 (por definir) | Pendiente de definir | Origen de ataques |

## Plan de pruebas

| ID     | Responsable | Tipo de origen | Escenario             | Objetivo de detección                                         |
| ------ | ----------- | -------------- | --------------------- | ------------------------------------------------------------- |
| ATK-01 | host-jhon   | Externo        | Reconocimiento HTTP   | Identificar solicitudes de reconocimiento web.                |
| ATK-02 | host-jhon   | Externo        | TCP SYN Flood         | Detectar solicitudes TCP anormales.                           |
| ATK-03 | host-jhon   | Externo        | ICMP Flood            | Detectar una frecuencia anormal de mensajes ICMP.             |
| ATK-04 | host-alice  | Interno        | ARP Spoofing          | Identificar asociaciones IP-MAC sospechosas.                  |
| ATK-05 | host-alice  | Interno        | UDP Flood             | Detectar un volumen anormal de paquetes UDP.                  |
| ATK-06 | host-bob    | Interno        | Directory Traversal   | Detectar patrones de acceso a rutas no autorizadas.           |
| ATK-07 | host-bob    | Interno        | HTTP Exploit Attempts | Identificar patrones asociados a intentos de explotación web. |
| ATK-08 | host-bob    | Interno        | SSH Brute Force       | Detectar intentos repetitivos de autenticación SSH.           |

## **2. Diferenciación de escenarios**

| Usuario   | Ubicación | Tipo de amenazas evaluadas                                    | Propósito                                                                       |
| --------- | --------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| **John**  | Externo   | Reconocimiento HTTP, TCP SYN Flood e ICMP Flood.              | Evaluar la seguridad perimetral frente al tráfico procedente de Internet.       |
| **Alice** | Interno   | ARP Spoofing y UDP Flood.                                     | Evaluar la detección de comportamientos anormales dentro de la LAN.             |
| **Bob**   | Interno   | Directory Traversal, HTTP Exploit Attempts y SSH Brute Force. | Evaluar la detección de solicitudes sospechosas dirigidas a servicios internos. |

## **3. Consideraciones**

- Los servidores utilizan contenedores Apache que sirven páginas HTML estáticas.
- SSH Brute Force solo aplica si existe un equipo con SSH habilitado.
- La detección de Suricata depende de que pueda observar el tráfico mediante la conexión correspondiente a los switches.
- Los escenarios deben realizarse en un entorno de laboratorio controlado.
- Las pruebas HTTP evalúan patrones sospechosos en las solicitudes; no implican que exista una vulnerabilidad real en los servidores.