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

# virtual_library      10.0.0.40:8001
# learning_platform    10.0.0.40:8002
# university_portal    10.0.0.40:8003
# grade_system         10.0.0.50:8101
# student_records      10.0.0.50:8102
# research_database    10.0.0.50:8103
# print_server         10.0.0.50:8104
# network_management   10.0.0.50:8105
# admin_panel          10.0.0.50:8480

# Hosts
<<<<<<< HEAD
ssh -L 8001::8001 -L 8002:10.0.0.40:8002 -L 8003:10.0.0.40:8003 -L 8101:10.0.0.50:8101 -L 8102:10.0.0.50:8102 -L 8103:10.0.0.50:8103 -L 8104:10.0.0.50:8104 -L 8105:10.0.0.50:8105 -L 8480:10.0.0.50:8480 -p 5821 usuario@IP_PUBLICA  # h1-profesor (host-bob)
=======
ssh -L 8001:10.0.0.40:8001 -L 8002:10.0.0.40:8002 -L 8003:10.0.0.40:8003 -L 8101:10.0.0.50:8101 -L 8102:10.0.0.50:8102 -L 8103:10.0.0.50:8103 -L 8104:10.0.0.50:8104 -L 8105:10.0.0.50:8105 -L 8480:10.0.0.50:8480 -p 5821 usuario@IP_PUBLICA  # h1-profesor (host-bob)
>>>>>>> b19772a ([Update] docs ips)
ssh -L 8001:10.0.0.40:8001 -L 8002:10.0.0.40:8002 -L 8003:10.0.0.40:8003 -L 8101:10.0.0.50:8101 -L 8102:10.0.0.50:8102 -L 8103:10.0.0.50:8103 -L 8104:10.0.0.50:8104 -L 8105:10.0.0.50:8105 -L 8480:10.0.0.50:8480 -p 5822 usuario@IP_PUBLICA  # h2-alumno (host-alice)

# Servidor
ssh -p 5823 usuario@IP_PUBLICA  # server

# Seguridad (Suricata)
ssh -p 5831 usuario@IP_PUBLICA  # node-sec-1
ssh -p 5832 usuario@IP_PUBLICA  # node-sec-2
```