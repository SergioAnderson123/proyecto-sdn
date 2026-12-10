# R2 MAB VM para despliegue único en ctrl-2

Este servicio adapta la implementación ya existente de `topologia14-deploy` a
la red Docker `sdn` de `redesign/arch-v2`. No publica el puerto 5001 en la red
externa. Solo admite MAC hija en `acc-1/1` o `acc-2/1` si encuentra exactamente
un padre Docente/Alumno autenticado en ese mismo punto. Cuota: dos hijas por
sesión padre; los flujos hijos expiran a los 60 segundos y la revocación del
padre elimina sus hijos.

Las sesiones quedan en el volumen nombrado `r2-mab-vm-state-ctrl2`. No activar
el modo etcd ni copiar snapshots entre nodos para este despliegue de un solo
controlador.

Pruebas locales:

```sh
python3 -m unittest -v test_mab_vm.py test_server.py
```
