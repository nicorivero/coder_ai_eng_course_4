---
category: operacion
tags: [metricas, alertas, guardia, mantenimiento, escalado, backups]
---

# Corvus MQ: Operación y monitoreo

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

## 1. Objetivo

Esta guía describe las tareas habituales de operación de un clúster de Corvus MQ en producción: monitoreo, alertas, mantenimiento planificado, escalado, backups y actualizaciones. Está dirigida al equipo de plataforma y a las guardias de soporte.

## 2. Monitoreo

### 2.1 Métricas expuestas

Cada nodo expone sus métricas en formato Prometheus en el puerto 9464, ruta `/metrics`. Las métricas más importantes son:

| Métrica | Tipo | Descripción |
|---|---|---|
| `corvus_node_up` | gauge | 1 si el nodo está activo y forma parte del clúster. |
| `corvus_cluster_coordinator` | gauge | 1 en el nodo que actualmente es coordinador. |
| `corvus_partition_under_replicated` | gauge | Cantidad de particiones con menos réplicas sincronizadas que el factor de replicación. |
| `corvus_partition_offline` | gauge | Cantidad de particiones sin líder disponible. |
| `corvus_messages_in_total` | counter | Mensajes recibidos por el nodo. |
| `corvus_bytes_in_total` | counter | Bytes recibidos por el nodo. |
| `corvus_consumer_group_lag` | gauge | Atraso del grupo de consumo, en mensajes, por tópico y partición. |
| `corvus_request_latency_seconds` | histogram | Latencia de las solicitudes de clientes. |
| `corvus_disk_usage_ratio` | gauge | Proporción de uso del disco de datos (0 a 1). |
| `corvus_dlq_messages_total` | counter | Mensajes enviados a colas de mensajes fallidos. |

### 2.2 Endpoints de salud

La API de administración, en el puerto 7480, ofrece dos endpoints de salud:

- `GET /health/live`: responde 200 si el proceso está corriendo. Se usa como liveness probe.
- `GET /health/ready`: responde 200 solo si el nodo se unió al clúster y terminó de recuperar sus particiones. Mientras el nodo está recuperando, responde 503. Se usa como readiness probe y para decidir cuándo continuar con el siguiente nodo en un reinicio progresivo.

### 2.3 Consola web

Corvus Console está disponible en `http://<nodo>:7480/console`. Muestra el estado de los nodos, la distribución de líderes, el atraso de cada grupo de consumo y el contenido de las colas `.dlq`. La consola permite reenviar mensajes de una DLQ a su tópico original con la acción "Reprocesar", que solo está habilitada para usuarios con permiso `admin` sobre el tópico.

## 3. Alertas recomendadas

Atalaya recomienda configurar como mínimo las siguientes alertas:

| Alerta | Condición | Severidad |
|---|---|---|
| Partición sin líder | `corvus_partition_offline > 0` durante 1 minuto | Crítica |
| Particiones sub-replicadas | `corvus_partition_under_replicated > 0` durante 10 minutos | Alta |
| Nodo caído | `corvus_node_up == 0` durante 2 minutos | Alta |
| Disco casi lleno | `corvus_disk_usage_ratio > 0.80` durante 15 minutos | Alta |
| Disco crítico | `corvus_disk_usage_ratio > 0.90` | Crítica |
| Atraso de consumo | `corvus_consumer_group_lag > 100000` durante 15 minutos | Media |
| Crecimiento de DLQ | `rate(corvus_dlq_messages_total[10m]) > 1` | Media |
| Latencia alta | p99 de `corvus_request_latency_seconds` mayor a 0,5 segundos durante 10 minutos | Media |

Cuando el uso del disco supera el 95%, el broker entra en **modo de protección**: rechaza nuevas escrituras con el error `CVS-5070` y solo acepta lecturas, para evitar la corrupción de segmentos. El modo de protección se desactiva automáticamente cuando el uso baja del 90%.

## 4. Procedimientos de guardia

### 4.1 Partición sin líder

1. Identificar las particiones afectadas con `corvusctl partition list --offline`.
2. Verificar si los nodos que tenían réplicas de esas particiones están activos con `corvusctl node list`.
3. Si un nodo está caído, intentar reiniciarlo. En cuanto vuelva y recupere sus datos, el coordinador reasignará el liderazgo.
4. Si ninguna réplica sincronizada está disponible y el negocio necesita restablecer el servicio, se puede forzar una **elección no limpia** con `corvusctl partition elect --unclean <tópico> <partición>`. Esta operación puede perder los mensajes que no llegaron a replicarse y requiere la aprobación del responsable de la plataforma.

### 4.2 Atraso de consumo elevado

1. Revisar con `corvusctl group describe <grupo>` qué particiones concentran el atraso.
2. Si el atraso está repartido en todas las particiones, el grupo necesita más consumidores. Escalar el servicio consumidor, teniendo en cuenta que no sirve tener más consumidores que particiones.
3. Si el atraso está en una sola partición, probablemente haya una clave de partición "caliente" o un mensaje que el consumidor no logra procesar. Revisar los logs del consumidor y la DLQ.

### 4.3 Disco casi lleno

1. Identificar los tópicos más grandes con `corvusctl topic list --sort size`.
2. Evaluar si se puede reducir la retención de los tópicos no críticos con `corvusctl config set retention.ms <valor> --topic <tópico>`.
3. Si no es posible reducir la retención, agregar capacidad de disco o un nodo nuevo y redistribuir particiones.
4. Nunca borrar manualmente archivos `.cseg` del directorio de datos: el broker perdería la consistencia de sus índices y el nodo no podrá arrancar.

## 5. Mantenimiento planificado

### 5.1 Reinicio progresivo

Para aplicar cambios de configuración no dinámicos o actualizar la versión sin cortar el servicio se realiza un reinicio progresivo, nodo por nodo:

1. Verificar que no haya particiones sub-replicadas.
2. Ejecutar `corvusctl node drain <id>` sobre el nodo a reiniciar. Este comando transfiere el liderazgo de sus particiones a otros nodos.
3. Reiniciar el servicio con `sudo systemctl restart corvus`.
4. Esperar a que `GET /health/ready` responda 200.
5. Ejecutar `corvusctl node undrain <id>` para que el nodo vuelva a recibir liderazgos.
6. Repetir con el siguiente nodo, dejando el coordinador actual para el final.

Reiniciar el coordinador al final reduce la cantidad de elecciones de coordinador durante el mantenimiento.

### 5.2 Ventanas de mantenimiento

Por política interna de Atalaya, los mantenimientos planificados en clústeres de producción se realizan los martes y jueves entre las 02:00 y las 05:00 (hora de Buenos Aires). Cualquier mantenimiento fuera de esa ventana requiere un pedido de cambio de emergencia aprobado por el responsable de la plataforma.

## 6. Escalado del clúster

### 6.1 Agregar un nodo

1. Instalar Corvus MQ en el nuevo servidor con un `node.id` que no esté en uso.
2. Agregar el nodo a la lista `cluster.seeds` de su propia configuración. No es necesario modificar la configuración de los nodos existentes.
3. Arrancar el servicio. El nodo se une al clúster pero no recibe particiones automáticamente.
4. Redistribuir particiones con `corvusctl cluster rebalance --plan` para revisar el plan y luego `corvusctl cluster rebalance --execute` para aplicarlo.

El rebalanceo copia datos entre nodos y consume ancho de banda. Por defecto se limita a 50 MB/s por nodo, valor que se puede ajustar con `--throttle-mbps`.

### 6.2 Quitar un nodo

1. Mover todas las particiones del nodo a otros nodos con `corvusctl node decommission <id>`.
2. Esperar a que el comando informe que el nodo no tiene particiones asignadas.
3. Detener el servicio y retirar el servidor.

Nunca debe quitarse un nodo si con eso el clúster queda con menos nodos que el factor de replicación de algún tópico.

## 7. Backups

Corvus MQ no reemplaza a una base de datos como sistema de registro, pero algunos equipos necesitan respaldar tópicos compactados que representan estado. Para eso se usa la exportación por tópico:

```bash
corvusctl topic export pagos.cliente.estado --output /backups/pagos-cliente-estado.cexp
```

El archivo `.cexp` contiene los mensajes con sus claves, cabeceras y marcas de tiempo, y puede restaurarse con `corvusctl topic import`. Los metadatos del clúster (tópicos, configuraciones y ACL) se respaldan aparte con `corvusctl cluster export-metadata`.

Atalaya recomienda ejecutar la exportación de metadatos una vez por día y conservar las copias durante 30 días.

## 8. Actualización de versiones

- Las actualizaciones de versión menor (por ejemplo, de 3.3 a 3.4) pueden hacerse con reinicio progresivo.
- Las actualizaciones de versión mayor (por ejemplo, de 2.x a 3.x) requieren pasar primero por la última versión menor de la serie anterior (2.9) y ejecutar `corvusctl cluster upgrade-check` antes de comenzar.
- No se soporta volver a una versión anterior después de que todos los nodos se actualizaron, porque el formato de los metadatos puede cambiar. Antes de actualizar, siempre debe exportarse la metadata del clúster.

Durante la actualización, el clúster puede funcionar con nodos de dos versiones menores consecutivas, pero no se deben crear tópicos ni cambiar configuraciones hasta terminar con todos los nodos.
