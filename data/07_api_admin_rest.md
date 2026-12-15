---
category: api
tags: [api rest, administracion, http, endpoints, automatizacion]
---

# Corvus MQ: API de administración REST

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

## 1. Introducción

La API de administración permite automatizar las mismas tareas que se hacen con `corvusctl` o desde Corvus Console: crear tópicos, consultar grupos de consumo, cambiar configuraciones y gestionar los nodos. De hecho, `corvusctl` es un cliente de esta API.

- Se publica en el puerto 7480 de cada nodo (parámetro `admin.port`), bajo el prefijo `/api/v1`.
- Cualquier nodo puede atender cualquier solicitud: si la operación requiere al coordinador, el nodo la reenvía internamente.
- Todas las respuestas son JSON con codificación UTF-8.

## 2. Autenticación

Cada solicitud debe incluir el encabezado `Authorization: Bearer <token>`. El token se valida contra `tokens.yaml`, igual que el de los clientes, y necesita el permiso `admin` sobre el recurso afectado. Para operaciones de clúster (nodos, configuración global) se requiere `admin` sobre el recurso especial `cluster`.

Las solicitudes sin token reciben `401`. Las solicitudes con un token válido pero sin permiso reciben `403` con el código `CVS-4030` en el cuerpo.

## 3. Formato de errores

Los errores siempre tienen la misma estructura:

```json
{
  "error": {
    "code": "CVS-4001",
    "message": "El tópico 'pagos.reembolso' no existe",
    "request_id": "7f3c9a12-5e0b-4d1e-9c2a-0b8f6d4e2a11"
  }
}
```

El `request_id` también aparece en los logs del broker y es el dato que pide soporte para investigar un problema.

## 4. Endpoints de tópicos

| Método y ruta | Descripción |
|---|---|
| `GET /api/v1/topics` | Lista los tópicos. Acepta `?prefix=` para filtrar por nombre. |
| `POST /api/v1/topics` | Crea un tópico. |
| `GET /api/v1/topics/{nombre}` | Devuelve la configuración efectiva y el estado de las particiones. |
| `PATCH /api/v1/topics/{nombre}` | Cambia parámetros dinámicos del tópico (retención, TTL, tamaño máximo de mensaje). |
| `POST /api/v1/topics/{nombre}/partitions` | Aumenta la cantidad de particiones. No se pueden reducir. |
| `DELETE /api/v1/topics/{nombre}` | Elimina el tópico y sus datos. Requiere `?confirm={nombre}`. |

Ejemplo de creación:

```bash
curl -X POST http://corvus-1:7480/api/v1/topics \
  -H "Authorization: Bearer $CORVUS_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name": "pagos.reembolso", "partitions": 12, "replication_factor": 3, "config": {"retention.hours": 72}}'
```

La creación devuelve `201` con el tópico creado. Si ya existe, devuelve `409` con el código `CVS-4009`. La operación es asíncrona del lado del clúster: el tópico puede tardar unos segundos en estar disponible en todos los nodos. El campo `status` de `GET /api/v1/topics/{nombre}` pasa de `creating` a `active` cuando todas las particiones tienen líder.

El parámetro de consulta `confirm` del `DELETE` es obligatorio y debe repetir el nombre del tópico. Es una protección contra borrados accidentales en scripts que construyen la URL con una variable vacía.

## 5. Endpoints de grupos de consumo

| Método y ruta | Descripción |
|---|---|
| `GET /api/v1/groups` | Lista los grupos de consumo con su estado y la cantidad de miembros. |
| `GET /api/v1/groups/{grupo}/lag` | Devuelve el atraso por tópico y partición. |
| `POST /api/v1/groups/{grupo}/offsets/reset` | Reinicia los offsets del grupo. |
| `DELETE /api/v1/groups/{grupo}` | Elimina un grupo sin miembros activos. |

El reinicio de offsets acepta tres estrategias en el campo `to`: `earliest`, `latest` o `timestamp` (con un campo `timestamp` en formato ISO 8601). Solo se puede ejecutar si el grupo no tiene consumidores conectados; en caso contrario devuelve `409` con el código `CVS-4090`.

## 6. Endpoints de clúster

| Método y ruta | Descripción |
|---|---|
| `GET /api/v1/cluster` | Estado general: nodos, coordinador actual y versión de cada nodo. |
| `GET /api/v1/cluster/config` | Configuración dinámica vigente. |
| `PATCH /api/v1/cluster/config` | Cambia parámetros dinámicos en todos los nodos. |
| `POST /api/v1/nodes/{id}/drain` | Mueve los líderes del nodo a otros nodos antes de un mantenimiento. |
| `POST /api/v1/nodes/{id}/undrain` | Permite que el nodo vuelva a recibir líderes. |
| `GET /api/v1/cluster/metadata/export` | Exporta la metadata del clúster (tópicos, configuración y offsets de grupos). |

El `drain` es el paso previo recomendado al reinicio de un nodo: reduce a cero las elecciones de líder durante el mantenimiento. La operación termina cuando `GET /api/v1/cluster` muestra `leaders: 0` para ese nodo.

## 7. Paginación y límites

- Los listados devuelven como máximo 100 elementos por página. La respuesta incluye `next_cursor`, que se envía en la siguiente solicitud como `?cursor=`. Cuando no hay más páginas, `next_cursor` es `null`.
- La API admite hasta 20 solicitudes por segundo por token. Al superarlo, responde `429` con el encabezado `Retry-After` en segundos y el código `CVS-4029`.
- Las operaciones que modifican el clúster (`POST`, `PATCH`, `DELETE`) quedan registradas en el log de auditoría de la edición Enterprise, con el nombre del token y el `request_id`.

## 8. Especificación OpenAPI

La especificación completa está disponible en `GET /api/v1/openapi.json` de cualquier nodo. Se puede usar para generar clientes en otros lenguajes. La especificación corresponde exactamente a la versión del nodo que la sirve, así que durante una actualización progresiva puede haber diferencias entre nodos.
