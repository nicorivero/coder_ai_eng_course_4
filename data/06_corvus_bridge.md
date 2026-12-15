---
category: replicacion
tags: [corvus bridge, enterprise, multi-region, failover, recuperacion ante desastres]
---

# Corvus MQ: Replicación entre regiones con Corvus Bridge

Versión del documento: 3.4 · Producto: Corvus MQ Enterprise 3.x · Fabricante: Atalaya Systems

## 1. Qué es Corvus Bridge

Corvus Bridge es el componente de la edición Enterprise que replica tópicos de un clúster origen a un clúster destino ubicado en otra región. La replicación es asíncrona: el productor recibe la confirmación del clúster origen sin esperar a la región remota. El atraso típico entre regiones es menor a 2 segundos.

Se usa para dos casos:

- **Recuperación ante desastres**: mantener una copia de los tópicos críticos en una segunda región para poder seguir operando si la región principal deja de estar disponible.
- **Distribución geográfica**: acercar los datos a consumidores que están en otra región, sin que tengan que leer a través de enlaces de alta latencia.

Corvus Bridge no reemplaza la replicación dentro del clúster: cada clúster mantiene su propio factor de replicación y sus réplicas sincronizadas.

## 2. Despliegue

Bridge corre como un proceso separado, `corvus-bridge`, instalado del lado del clúster destino. Se recomienda desplegar al menos dos instancias por cada enlace para tener alta disponibilidad; las instancias se reparten las particiones automáticamente.

La configuración está en `/etc/corvus/bridge.yaml`:

```yaml
links:
  - name: ba-a-sp
    source:
      bootstrap: "corvus-ba-1:7401,corvus-ba-2:7401"
      token_env: BRIDGE_SOURCE_TOKEN
    target:
      bootstrap: "corvus-sp-1:7401,corvus-sp-2:7401"
      token_env: BRIDGE_TARGET_TOKEN
    topics:
      include: ["pagos.*", "auditoria.*"]
      exclude: ["*.dlq"]
    topic_prefix: "ba."
    sync_offsets: true
```

- `topic_prefix` se agrega al nombre del tópico en el destino. Con el ejemplo anterior, `pagos.orden.creada` se replica como `ba.pagos.orden.creada`. El prefijo evita ciclos cuando hay replicación en ambos sentidos.
- `sync_offsets: true` traduce y copia los offsets confirmados de los grupos de consumo, para que un grupo pueda continuar en el destino cerca de donde estaba en el origen.
- Las colas `.dlq` se excluyen por defecto: los mensajes fallidos se reprocesan en la región donde fallaron.

El token de origen necesita permiso `consume` sobre los tópicos incluidos; el de destino, permiso `publish` y `admin` sobre los tópicos con el prefijo.

## 3. Garantías y orden

- Dentro de una partición, Bridge preserva el orden de los mensajes.
- La entrega al destino es **al menos una vez**: ante un reinicio de Bridge, algunos mensajes pueden replicarse dos veces. Los consumidores del destino deben ser idempotentes.
- La cantidad de particiones del tópico destino se iguala a la del origen. Si se agregan particiones en el origen, Bridge las crea en el destino en menos de 5 minutos.
- Los encabezados del mensaje se copian sin cambios, y Bridge agrega `x-corvus-origin` con el nombre del enlace.

## 4. Monitoreo de Bridge

Cada instancia de Bridge expone métricas en el puerto 9465:

| Métrica | Descripción |
|---|---|
| `corvus_bridge_lag_seconds` | Antigüedad del último mensaje replicado respecto del origen, por enlace y tópico. |
| `corvus_bridge_lag_messages` | Mensajes pendientes de replicar, por enlace y partición. |
| `corvus_bridge_link_up` | 1 si el enlace puede leer del origen y escribir en el destino. |
| `corvus_bridge_replicated_total` | Mensajes replicados desde el arranque. |

Alertas recomendadas: `corvus_bridge_lag_seconds > 30` durante 5 minutos (advertencia) y `corvus_bridge_link_up == 0` durante 2 minutos (crítica).

## 5. Conmutación por error (failover) a la región secundaria

Cuando la región principal no está disponible, el procedimiento para mover el tráfico a la región secundaria es:

1. **Confirmar la caída**: verificar que la región principal no responde desde más de un punto de la red. Una caída parcial del enlace entre regiones no justifica un failover.
2. **Registrar el atraso**: anotar el último valor de `corvus_bridge_lag_seconds`. Los mensajes publicados en la región principal durante ese período pueden no haberse replicado y se consideran en riesgo.
3. **Detener Bridge**: ejecutar `corvusctl bridge pause --link ba-a-sp` en la región secundaria para que no intente reconectarse al origen mientras se promueve el destino.
4. **Promover los tópicos**: ejecutar `corvusctl bridge promote --link ba-a-sp`. El comando habilita la escritura en los tópicos replicados, que hasta ese momento eran de solo lectura para los clientes.
5. **Redirigir a los clientes**: cambiar el `bootstrap` de productores y consumidores a la región secundaria, normalmente mediante el registro DNS del clúster. Los consumidores continúan desde los offsets sincronizados por `sync_offsets`.

El objetivo de punto de recuperación (RPO) es el atraso registrado en el paso 2. El objetivo de tiempo de recuperación (RTO) depende de la velocidad de propagación del cambio de DNS; con un TTL de 60 segundos, suele quedar por debajo de 5 minutos.

## 6. Volver a la región principal (failback)

Cuando la región principal se recupera, no se debe volver a usarla de inmediato, porque sus tópicos no tienen los mensajes publicados durante la caída. El procedimiento es:

1. Crear un enlace en sentido inverso (de la secundaria a la principal) y esperar a que `corvus_bridge_lag_messages` llegue a 0.
2. Detener a los productores durante la ventana de corte.
3. Esperar a que el atraso vuelva a 0, redirigir a los clientes a la región principal y eliminar el enlace inverso con `corvusctl bridge delete --link <nombre>`.

## 7. Limitaciones

- Bridge no replica la configuración del clúster, los tokens ni las ACL: deben gestionarse en cada región, idealmente desde el mismo repositorio de configuración.
- Los mensajes con TTL vencido en el origen no se replican.
- Un enlace soporta hasta 2000 particiones. Para más, se deben definir varios enlaces con filtros `include` distintos.
