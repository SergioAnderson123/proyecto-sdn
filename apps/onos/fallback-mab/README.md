# Fallback MAB acotado a ctrl-2

Esta app observa solicitudes ARP únicamente en `acc-1/1` y `acc-2/1`. En ctrl-2
instala una regla aditiva de prioridad 40004 con un medidor DROP de 10 paquetes/s
y ráfaga de 10; la regla envía el paquete al controlador y continúa por tabla 60.
El medidor limita la trama completa, así que el exceso sobre 10 pps se descarta
en ese puerto. No crea una regla de broadcast, no toca los flujos existentes de
R1/R2 y no altera los medidores EAPOL/DHCP.

Una caché por MAC/puerto, cola de un trabajador y tamaño máximo 32 limitan las
consultas HTTP. En el clúster de un solo nodo, la instancia ONOS activa trabaja
sin depender de que su node ID coincida con la IP de administración. Si ONOS
forma parte de un clúster de varios nodos, la app queda inactiva por defecto;
se debe fijar `MAB_ACTIVE_NODE` al ID local de ctrl-2 antes de instalarla. Esto
reduce disponibilidad ante la caída de ctrl-2: este despliegue no ofrece
failover MAB.

El mapper conserva la decisión LDAP de IoT registrada en VLAN 30. Solo las MAC
no registradas se remiten al servicio R2 MAB de VM, que exige un padre Docente o
Alumno autorizado en el mismo puerto, limita a dos hijos por sesión y confirma
el flujo temporal antes de aceptar. El estado R2 se guarda en un volumen Docker
persistente local a ctrl-2.

## Build y pruebas

```sh
./construir.sh
```

## Despliegue controlado

El build genera el OAR, pero no instala nada. El preflight debe verificar que
ctrl-2 es maestro de ambos switches de acceso, que cada switch conserva la regla
global ARP de tabla 0/prioridad 40002 (OUTPUT CONTROLLER y luego tabla 60), y que
no hay regla previa de prioridad 40004 en esos puertos. La regla 40004 de la app
es más específica por puerto y añade el medidor; conserva el mismo camino al
controlador y a la tabla 60. En tabla 60 ya existen reglas ARP de
`org.campus.gatewayarp` con prioridad 300 para el puerto 1.

Primero se levanta únicamente el servicio R2 con `compose.mab.yml` usando
`--no-deps` y se comprueba su estado saludable. Después se instala y activa el
OAR por REST. No se reinician ONOS, mapper, LDAP ni RADIUS. Al terminar se
verifican el medidor ADDED, las dos reglas de la app, el salto a tabla 60 y la
salud del servicio.

Rollback: desactivar `pe.edu.sdn.fallback-mab` retira solo sus flujos y medidores;
detener/eliminar el contenedor R2 no borra `r2-mab-vm-state-ctrl2`. No eliminar
ese volumen al revertir.

La app registra además interés por ARP solo para esos dos dispositivos y
puertos, usando prioridad reactiva 5. El destino HTTP usa la puerta de enlace
Docker `10.50.0.1` (evita el guion bajo inválido para `java.net.http` en el
hostname del contenedor `policy_mapper`). El flujo guardia 40004 sigue siendo el
que entrega los ARP al controlador y aplica el medidor antes de continuar a la
tabla 60; la solicitud de paquetes no crea una regla global en todos los
switches.
