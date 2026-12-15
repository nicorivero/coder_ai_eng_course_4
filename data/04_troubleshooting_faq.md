---
category: troubleshooting
tags: [codigos de error, faq, diagnostico]
---

# Corvus MQ: Troubleshooting y preguntas frecuentes

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

## 1. Cómo leer los códigos de error

Todos los errores de Corvus MQ tienen el formato `CVS-NNNN`. El primer dígito indica la categoría:

- **CVS-4xxx**: errores del cliente. La solicitud es inválida o no está autorizada; reintentar sin cambiar nada no la resuelve.
- **CVS-5xxx**: errores del broker o del clúster. Pueden ser temporales (por ejemplo, durante una elección de líder) y muchas veces se resuelven reintentando.

Los clientes oficiales reintentan automáticamente los errores `CVS-5xxx` marcados como temporales, con backoff exponencial, hasta agotar `request_timeout_ms`.

## 2. Errores del cliente (CVS-4xxx)

### CVS-4001: Tópico inexistente

El productor o consumidor intentó usar un tópico que no existe y `topic.auto_create` está deshabilitado.

**Solución**: verificar el nombre del tópico (es sensible a mayúsculas y solo admite minúsculas) y crearlo con `corvusctl topic create` si corresponde.

### CVS-4013: Mensaje demasiado grande

El cuerpo del mensaje supera `message.max_bytes` (1 MB por defecto).

**Solución**: reducir el tamaño del mensaje, por ejemplo guardando el contenido pesado en un almacenamiento de objetos y enviando solo la referencia. Si es imprescindible, subir `message.max_bytes` hasta un máximo de 8 MB. Tener en cuenta que mensajes grandes aumentan la latencia de replicación de toda la partición.

### CVS-4029: Límite de solicitudes excedido

La aplicación superó la cuota de solicitudes configurada para su token. Las cuotas se definen en `tokens.yaml` con el campo `quota.requests_per_second`.

**Solución**: revisar si el cliente está enviando mensajes de a uno sin agrupar. Aumentar `linger_ms` y `batch_max_bytes` en el productor suele reducir mucho la cantidad de solicitudes. Si el volumen es legítimo, pedir al equipo de plataforma que aumente la cuota.

### CVS-4030: Acceso denegado

El token es válido pero no tiene ninguna ACL que habilite la operación sobre el tópico.

**Solución**: revisar las ACL del token en `tokens.yaml`. Recordar que los comodines solo funcionan al final del nombre: `pagos.*` es válido, pero `*.orden` no lo es. Los cambios se aplican solos en hasta 60 segundos.

### CVS-4031: Token inválido o vencido

El token enviado por el cliente no coincide con ningún hash registrado en `tokens.yaml`, o el token tiene definido un campo `expires_at` cuya fecha ya pasó.

**Solución**:

1. Verificar que la aplicación esté leyendo el token correcto (es común que un entorno use el token de otro entorno).
2. Calcular el SHA-256 del token y compararlo con el valor `token_sha256` del archivo.
3. Si el token venció, generar uno nuevo, registrar su hash y actualizar el secreto de la aplicación.
4. Esperar hasta 60 segundos para que el broker recargue el archivo.

En la edición Enterprise con LDAP, este mismo código indica que las credenciales LDAP fueron rechazadas por el directorio.

### CVS-4090: Grupo de consumo activo

Se intentó reiniciar offsets o eliminar un grupo de consumo que todavía tiene consumidores conectados.

**Solución**: detener todas las instancias del servicio consumidor, esperar a que venza `consumer.session_timeout_ms` (30 segundos por defecto) y volver a ejecutar el comando.

### CVS-4091: Rebalanceo de grupo en curso

El consumidor intentó confirmar un offset mientras el grupo estaba redistribuyendo particiones, por ejemplo porque se agregó o quitó una instancia.

**Solución**: es un error esperable durante despliegues. El cliente debe descartar el lote en curso y volver a leer desde el último offset confirmado. Si ocurre de forma continua, revisar si alguna instancia del consumidor se reinicia en bucle o si el procesamiento de un lote tarda más que `consumer.session_timeout_ms`.

## 3. Errores del broker (CVS-5xxx)

### CVS-5002: Identificador de nodo en conflicto

Un nodo intentó unirse al clúster con un `node.id` distinto al que registró en su primer arranque, o con un identificador que ya usa otro nodo.

**Solución**: restaurar el `node.id` original en `corvus.toml`. Si el nodo es nuevo y se reutilizó un disco de otro nodo, vaciar el directorio de datos antes de arrancar.

### CVS-5010: Permisos inseguros en archivos de TLS

Los archivos de certificado o clave privada tienen permisos más abiertos que `600` o no pertenecen al usuario `corvus`.

**Solución**:

```bash
sudo chown corvus:corvus /etc/corvus/tls/*
sudo chmod 600 /etc/corvus/tls/*
sudo systemctl restart corvus
```

### CVS-5030: Sin quórum

El clúster no tiene la mayoría de nodos necesaria para elegir coordinador. Mientras dura esta situación no se pueden crear tópicos, cambiar configuraciones ni reasignar líderes. Las particiones cuyo líder sigue activo continúan aceptando lecturas y escrituras.

**Solución**: recuperar los nodos caídos. Si un nodo se perdió de forma definitiva y el clúster no puede recuperar quórum, seguir el procedimiento de recuperación de desastres, que requiere soporte de Atalaya.

### CVS-5040: Líder no disponible

La partición está en medio de una elección de líder. Es temporal y los clientes oficiales lo reintentan automáticamente.

**Solución**: si persiste más de 1 minuto, seguir el procedimiento "Partición sin líder" de la guía de operación.

### CVS-5051: Réplicas sincronizadas insuficientes

El productor usa `acks = quorum` y no hay suficientes réplicas sincronizadas para confirmar la escritura. Suele aparecer cuando uno o más nodos están caídos o muy atrasados.

**Solución**: revisar la métrica `corvus_partition_under_replicated` y el estado de los nodos. No se recomienda bajar el nivel de acks para "destrabar" la situación en tópicos críticos, porque se arriesga la pérdida de mensajes.

### CVS-5070: Modo de protección por disco

El uso del disco de datos superó el 95% y el broker rechaza escrituras.

**Solución**: liberar espacio reduciendo la retención de tópicos no críticos o agregando capacidad. El broker vuelve a aceptar escrituras cuando el uso baja del 90%. No borrar archivos `.cseg` a mano.

## 4. Problemas frecuentes sin código de error

### 4.1 Los mensajes llegan desordenados

Corvus MQ solo garantiza el orden dentro de una partición. Si los mensajes de una misma entidad se envían sin clave de partición, se distribuyen en round-robin y pueden procesarse en cualquier orden.

**Solución**: enviar los mensajes con una clave estable (por ejemplo, el identificador de la orden). Además, verificar que el consumidor no procese mensajes de la misma partición en paralelo con varios hilos.

### 4.2 Se reciben mensajes duplicados

Es el comportamiento esperado de la semántica al menos una vez, especialmente después de reinicios del consumidor o rebalanceos del grupo.

**Solución**: hacer que el procesamiento sea idempotente, usando la cabecera `corvus-message-id` para descartar mensajes ya procesados.

### 4.3 El consumidor no recibe mensajes nuevos

Causas frecuentes:

- Hay más consumidores que particiones en el grupo, y la instancia observada quedó inactiva.
- El consumidor arrancó con la opción `start_from = latest` y no hubo publicaciones nuevas desde entonces.
- Los mensajes tienen la cabecera `corvus-ttl-seconds` y vencieron antes de ser leídos.

### 4.4 Latencia alta de publicación

Revisar en este orden: el nivel de `acks`, la latencia de red entre nodos, la métrica de particiones sub-replicadas y el uso de disco. Una réplica lenta puede demorar todas las confirmaciones con `acks = quorum` si el factor de replicación es 3 y otra réplica está caída.

## 5. Preguntas frecuentes

**¿Corvus MQ soporta el protocolo de Kafka o AMQP?**
No. Corvus MQ usa un protocolo binario propio sobre TCP. Para integrarse con otros sistemas se usan los clientes oficiales o conectores desarrollados por cada equipo.

**¿Se puede reducir la cantidad de particiones de un tópico?**
No. Solo se pueden aumentar. Para reducirlas hay que crear un tópico nuevo con menos particiones y migrar productores y consumidores.

**¿Cuánto tiempo se guardan los mensajes?**
Depende de la política de retención del tópico. Por defecto, 7 días.

**¿Cuántos nodos admite un clúster?**
Hasta 3 nodos en la edición Community y hasta 15 en la edición Enterprise.

**¿Se puede usar Corvus MQ en Windows?**
Solo para desarrollo, mediante la imagen de contenedor. No hay soporte para Windows en producción.

**¿Dónde se reportan los incidentes?**
Los incidentes de severidad crítica se informan al canal de guardia de la plataforma y, en clientes Enterprise, al soporte de Atalaya Systems, que tiene un tiempo de primera respuesta de 1 hora para incidentes críticos.

**¿Qué pasa con los mensajes que fallan una y otra vez?**
Después de `consumer.max_redeliveries` rechazos (5 por defecto) se mueven a la cola `<tópico>.dlq`, desde donde pueden reprocesarse con Corvus Console.
