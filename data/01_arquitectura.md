---
category: arquitectura
tags: [conceptos, cluster, almacenamiento, seguridad, ediciones]
---

# Corvus MQ: Guía de arquitectura

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

## 1. Qué es Corvus MQ

Corvus MQ es un message broker distribuido desarrollado por Atalaya Systems para el intercambio de mensajes entre servicios internos. Está pensado para cargas de trabajo transaccionales de tamaño medio, donde se necesita entrega garantizada, orden por clave y una operación sencilla, sin la complejidad de administrar un ecosistema de streaming completo.

Corvus MQ se distribuye en dos ediciones:

- **Corvus MQ Community**: incluye el broker, el cliente oficial y la consola web de administración. Permite clústeres de hasta 3 nodos.
- **Corvus MQ Enterprise**: agrega replicación entre regiones (Corvus Bridge), autenticación integrada con LDAP, auditoría de accesos y clústeres de hasta 15 nodos.

Ambas ediciones comparten el mismo formato de almacenamiento, por lo que es posible migrar de Community a Enterprise sin exportar ni reimportar datos. La migración consiste en reemplazar el binario e instalar el archivo de licencia en `/etc/corvus/license.key`.

## 2. Conceptos principales

### 2.1 Tópicos

Un **tópico** es un canal lógico al que los productores publican mensajes. Cada tópico tiene un nombre único dentro del clúster, de hasta 120 caracteres, y solo admite letras minúsculas, números, guiones y puntos. Por convención, Atalaya recomienda nombrar los tópicos con el formato `dominio.entidad.evento`, por ejemplo `pagos.orden.creada`.

### 2.2 Particiones

Cada tópico se divide en **particiones**. Una partición es una secuencia ordenada e inmutable de mensajes. El orden de los mensajes se garantiza únicamente dentro de una misma partición, nunca entre particiones distintas.

El número de particiones se define al crear el tópico y puede aumentarse, pero nunca reducirse. El valor por defecto es 6 particiones y el máximo permitido por tópico es 256.

Cuando un productor envía un mensaje con una **clave de partición**, Corvus MQ calcula un hash Murmur3 de la clave y asigna el mensaje siempre a la misma partición. Si el mensaje no tiene clave, se distribuye en round-robin entre las particiones disponibles.

### 2.3 Segmentos

Internamente, cada partición se almacena en disco como una serie de **segmentos**. Un segmento es un archivo de log con extensión `.cseg`. Cuando un segmento alcanza 256 MB o 1 hora de antigüedad (lo que ocurra primero), se cierra y se abre uno nuevo. Solo el segmento activo recibe escrituras; los segmentos cerrados son de solo lectura y son los únicos candidatos a ser eliminados por la política de retención.

### 2.4 Grupos de consumo

Los consumidores se organizan en **grupos de consumo**. Dentro de un grupo, cada partición es leída por un único consumidor a la vez, lo que permite escalar horizontalmente el procesamiento agregando consumidores al grupo. Si un grupo tiene más consumidores que particiones, los consumidores sobrantes quedan inactivos en espera.

Cada grupo de consumo mantiene su propio **offset** por partición, es decir, la posición del último mensaje confirmado. Los offsets se almacenan en un tópico interno llamado `__corvus_offsets`, que no debe modificarse manualmente.

### 2.5 Mensajes

Un mensaje de Corvus MQ tiene los siguientes componentes:

- **Clave** (opcional): usada para el particionado. Tamaño máximo: 1 KB.
- **Cabeceras** (opcionales): pares clave-valor de texto, hasta 32 cabeceras por mensaje.
- **Cuerpo**: contenido binario del mensaje. Tamaño máximo por defecto: 1 MB, configurable hasta 8 MB con el parámetro `message.max_bytes`.
- **Marca de tiempo**: asignada por el broker al momento de persistir el mensaje.

Corvus MQ no interpreta el contenido del cuerpo. Los equipos suelen usar JSON o Protobuf, pero el broker no valida el formato.

## 3. Arquitectura del clúster

### 3.1 Nodos y roles

Un clúster de Corvus MQ está formado por varios **nodos** idénticos. Todos los nodos pueden recibir conexiones de productores y consumidores, pero en cada momento existe un único nodo con el rol de **coordinador**.

El coordinador es responsable de:

- Mantener los metadatos del clúster (tópicos, particiones, grupos de consumo).
- Asignar el líder de cada partición.
- Detectar la caída de nodos y reasignar el liderazgo de sus particiones.

La elección del coordinador se realiza mediante el protocolo de consenso Raft, implementado dentro del propio broker. Corvus MQ no depende de servicios externos de coordinación como ZooKeeper o etcd.

Para que el clúster pueda elegir coordinador se necesita quórum, es decir, la mayoría de los nodos con derecho a voto. Por este motivo Atalaya recomienda clústeres con un número impar de nodos: 3 nodos toleran la caída de 1, y 5 nodos toleran la caída de 2.

### 3.2 Líderes y réplicas

Cada partición tiene un **líder** y un conjunto de **réplicas seguidoras**. Las escrituras siempre van al líder, que las replica a los seguidores. El **factor de replicación** por defecto es 3 y puede configurarse por tópico entre 1 y 5.

Una réplica se considera **sincronizada** (in-sync) cuando no está atrasada más de 10 segundos respecto del líder. Este umbral se controla con el parámetro `replica.lag_max_ms`, cuyo valor por defecto es 10000.

### 3.3 Confirmación de escrituras

Los productores eligen el nivel de confirmación (acks) con el que trabajan:

| Nivel | Significado | Riesgo de pérdida |
|---|---|---|
| `none` | El productor no espera confirmación. | Alto |
| `leader` | Se confirma cuando el líder persiste el mensaje. | Medio |
| `quorum` | Se confirma cuando la mayoría de las réplicas sincronizadas lo persisten. | Bajo |

El valor por defecto del cliente oficial es `quorum`. Para tópicos de pagos y facturación, la política interna de Atalaya exige `quorum` sin excepciones.

## 4. Almacenamiento y retención

### 4.1 Directorio de datos

Los datos se guardan por defecto en `/var/lib/corvus/data`. Dentro de ese directorio hay una carpeta por tópico y, dentro de ella, una carpeta por partición con sus segmentos `.cseg` y los índices `.cidx` asociados.

Se recomienda usar discos SSD dedicados y un sistema de archivos XFS. No se soportan sistemas de archivos de red (NFS, SMB) para el directorio de datos, porque no garantizan la semántica de `fsync` que necesita el broker.

### 4.2 Política de retención

Cada tópico tiene una política de retención que define cuándo se eliminan los segmentos cerrados. Las opciones son:

- **Por tiempo**: se eliminan los segmentos cuyos mensajes superan cierta antigüedad. Valor por defecto: 7 días (`retention.ms = 604800000`).
- **Por tamaño**: se eliminan los segmentos más antiguos cuando la partición supera un tamaño máximo (`retention.bytes`). Por defecto está deshabilitada (valor `-1`).
- **Compactación**: en lugar de borrar por antigüedad, se conserva solo el último mensaje de cada clave. Se activa con `cleanup.policy = compact` y es útil para tópicos que representan el estado actual de una entidad.

El proceso de limpieza se ejecuta cada 5 minutos en cada nodo.

### 4.3 Mensajes con TTL

Además de la retención del tópico, un productor puede indicar un TTL por mensaje mediante la cabecera `corvus-ttl-seconds`. Los mensajes vencidos no se entregan a los consumidores, aunque físicamente permanecen en el segmento hasta que la política de retención lo elimine.

## 5. Garantías de entrega

Corvus MQ ofrece entrega **al menos una vez** (at-least-once). Esto significa que, ante fallas de red o reinicios del consumidor, un mismo mensaje puede entregarse más de una vez. Las aplicaciones consumidoras deben ser idempotentes.

Para ayudar con la idempotencia, cada mensaje recibe un identificador único, `corvus-message-id`, generado por el broker con formato ULID. Los consumidores pueden guardar los identificadores procesados recientemente para descartar duplicados.

Corvus MQ **no** ofrece semántica exactamente una vez (exactly-once) ni transacciones que abarquen varios tópicos. Si un caso de uso necesita atomicidad entre tópicos, la recomendación es aplicar el patrón outbox en la base de datos del servicio productor.

### 5.1 Cola de mensajes fallidos

Cuando un consumidor rechaza explícitamente un mensaje (operación `nack`) más veces que el máximo configurado, el broker lo mueve a una **cola de mensajes fallidos** (dead letter queue). El nombre de esa cola es el nombre del tópico original con el sufijo `.dlq`. El número máximo de reintentos por defecto es 5 y se configura por grupo de consumo con `consumer.max_redeliveries`.

Los mensajes en la DLQ conservan todas sus cabeceras originales y suman la cabecera `corvus-dlq-reason` con el motivo del último rechazo.

## 6. Seguridad

### 6.1 Cifrado en tránsito

Todas las conexiones de clientes y la comunicación entre nodos pueden cifrarse con TLS 1.3. En la edición Enterprise, TLS es obligatorio y no puede desactivarse. En Community viene desactivado por defecto y se habilita con `tls.enabled = true`.

### 6.2 Autenticación

Corvus MQ soporta dos mecanismos de autenticación:

- **Tokens estáticos**: cada aplicación recibe un token que se define en el archivo `/etc/corvus/tokens.yaml`. Disponible en ambas ediciones.
- **LDAP**: los usuarios se validan contra un directorio corporativo. Solo disponible en Enterprise.

### 6.3 Autorización

Los permisos se definen mediante listas de control de acceso (ACL) por tópico, con tres operaciones posibles: `publish`, `consume` y `admin`. Las ACL admiten comodines al final del nombre, por ejemplo `pagos.*`. Si una aplicación no tiene ninguna ACL que la habilite, el acceso se rechaza con el error `CVS-4030`.

## 7. Componentes adicionales

- **Corvus Console**: consola web para ver tópicos, grupos de consumo, atraso (lag) y estado de los nodos.
- **corvusctl**: herramienta de línea de comandos para administrar el clúster.
- **Corvus Bridge** (solo Enterprise): replica tópicos de forma asíncrona entre clústeres de distintas regiones, con un atraso típico menor a 2 segundos.
- **Exportador de métricas**: expone métricas en formato Prometheus, descritas en la guía de operación.
