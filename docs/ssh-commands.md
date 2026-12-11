```shell
# Switch de borde
ssh usuario@IP_PUBLICA

# Controladores ONOS
ssh -L 8181:localhost:8181 -p 5801 usuario@IP_PUBLICA  # node-ctrl-1
ssh -L 8181:localhost:8181 -p 5802 usuario@IP_PUBLICA  # node-ctrl-2
ssh -L 8181:localhost:8181 -p 5803 usuario@IP_PUBLICA  # node-ctrl-3

# Switches de acceso
ssh -p 5812 usuario@IP_PUBLICA  # sw-acc-1
ssh -p 5811 usuario@IP_PUBLICA  # sw-acc-2

# Switches core
ssh -p 5813 usuario@IP_PUBLICA  # sw-core-1
ssh -p 5814 usuario@IP_PUBLICA  # sw-core-2

# Hosts
ssh -L 8001:192.168.201.23:8001 -L 8002:192.168.201.23:8002 -L 8003:192.168.201.23:8003 -L 8101:192.168.201.23:8101 -L 8102:192.168.201.23:8102 -L 8103:192.168.201.23:8103 -L 8104:192.168.201.23:8104 -L 8105:192.168.201.23:8105 -L 8480:192.168.201.23:8480 -p 5821 usuario@IP_PUBLICA  # h1-profesor (host-bob)
ssh -L 8001:192.168.201.23:8001 -L 8002:192.168.201.23:8002 -L 8003:192.168.201.23:8003 -L 8101:192.168.201.23:8101 -L 8102:192.168.201.23:8102 -L 8103:192.168.201.23:8103 -L 8104:192.168.201.23:8104 -L 8105:192.168.201.23:8105 -L 8480:192.168.201.23:8480 -p 5822 usuario@IP_PUBLICA  # h2-alumno (host-alice)

# Servidor
ssh -p 5823 usuario@IP_PUBLICA  # server

# Seguridad (Suricata)
ssh -p 5831 usuario@IP_PUBLICA  # node-sec-1
ssh -p 5832 usuario@IP_PUBLICA  # node-sec-2
```