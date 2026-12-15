---
category: release-notes
tags: [versiones, changelog, novedades, cambios incompatibles, deprecaciones]
---

# Corvus MQ: Notas de versión de la serie 3.x

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

Este documento resume las novedades, los cambios incompatibles y las deprecaciones de cada versión menor de la serie 3.x. Para el procedimiento de actualización, ver la guía de operación.

## Corvus MQ 3.4

Fecha de publicación: marzo de 2026.

**Novedades**

- Compresión `zstd` para los lotes de mensajes, además de `lz4` y `gzip`. Se activa en el productor con la opción `compression="zstd"`. En las pruebas internas redujo el uso de disco un 35% respecto de `lz4` con mensajes JSON.
- Cuotas por token: el parámetro `quota.bytes_per_second` de `tokens.yaml` limita el caudal de publicación de cada aplicación. Al superarlo, el broker responde con `CVS-4029`.
- Corvus Bridge sincroniza los offsets de los grupos de consumo (`sync_offsets`), lo que permite que un grupo continúe en la región secundaria después de un failover.
- El endpoint `GET /api/v1/cluster/metadata/export` reemplaza al comando `corvusctl metadata dump`.

**Correcciones**

- Se corrigió un caso en el que un consumidor con `max_poll_interval_ms` muy bajo provocaba rebalanceos continuos del grupo.
- La consola web ya no muestra un atraso negativo cuando se reinician los offsets de un grupo mientras está vacío.

**Deprecaciones**

- `corvusctl metadata dump` queda deprecado y se eliminará en 4.0.

## Corvus MQ 3.3

Fecha de publicación: octubre de 2025.

**Novedades**

- Mensajes con TTL: el parámetro de tópico `message.ttl.seconds` descarta los mensajes no consumidos después del tiempo indicado, aunque la política de retención los conservaría.
- Reinicio de offsets por fecha: `corvusctl group reset-offsets --to-timestamp` y la estrategia `timestamp` en la API.
- Nuevo endpoint `POST /api/v1/nodes/{id}/drain` para mover los líderes antes de un mantenimiento.

**Cambios incompatibles**

- El valor por defecto de `auto_commit` en los clientes oficiales pasó de `true` a `false`. Las aplicaciones que dependían de la confirmación automática deben configurarla de forma explícita o, mejor, confirmar después de procesar.

**Correcciones**

- Se corrigió una pérdida de memoria en nodos con más de 5000 particiones.

## Corvus MQ 3.2

Fecha de publicación: mayo de 2025.

**Novedades**

- Cola de mensajes fallidos (DLQ) configurable por tópico, con el sufijo `.dlq` y la acción "Reprocesar" en la consola.
- Autenticación con LDAP en la edición Enterprise, con el mismo código `CVS-4031` para credenciales rechazadas.
- El exportador de métricas agrega `corvus_dlq_messages_total`.

**Cambios incompatibles**

- Los archivos de TLS deben tener permisos `0600` o más restrictivos. Con permisos más abiertos, el nodo no arranca y registra `CVS-5010`.

## Corvus MQ 3.1

Fecha de publicación: diciembre de 2024.

**Novedades**

- Productor idempotente (`enable_idempotence`), activado por defecto en los clientes oficiales.
- Endpoints de salud `/health/live` y `/health/ready` en la API de administración.
- Cliente de Python con soporte para `asyncio` (`corvus.aio`).

**Deprecaciones**

- El parámetro `acks=leader` queda deprecado en favor de `acks=one`, que tiene el mismo comportamiento.

## Corvus MQ 3.0

Fecha de publicación: julio de 2024.

**Novedades**

- Nuevo motor de consenso basado en Raft, que reemplaza al coordinador externo de la serie 2.x. El clúster ya no depende de un servicio de coordinación separado.
- Formato de almacenamiento por segmentos con índices de offset y de tiempo.
- Nueva API de administración REST versionada bajo `/api/v1`.

**Cambios incompatibles**

- La actualización desde 2.x requiere pasar primero por 2.9 y ejecutar `corvusctl cluster upgrade-check`.
- Los clientes 2.x no pueden conectarse a brokers 3.x: fallan en el handshake con `CVS-4002`.
- Se eliminó el protocolo de texto heredado en el puerto 7300.

## Política de soporte

Atalaya da soporte a las dos últimas versiones menores de la serie vigente. Con la publicación de 3.4, la versión 3.2 dejó de recibir correcciones; solo se publican parches de seguridad críticos hasta septiembre de 2026.
