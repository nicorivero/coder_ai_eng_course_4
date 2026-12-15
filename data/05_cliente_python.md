---
category: desarrollo
tags: [cliente, python, sdk, productor, consumidor, excepciones]
---

# Corvus MQ: Guía del cliente de Python

Versión del documento: 3.4 · Producto: corvus-client 3.x · Fabricante: Atalaya Systems

## 1. Instalación

El cliente oficial de Python se distribuye en PyPI con el nombre `corvus-client` y requiere Python 3.10 o superior:

```bash
pip install "corvus-client>=3.4,<4"
```

La versión mayor del cliente debe coincidir con la del broker: `corvus-client` 3.x se conecta a brokers 3.x. Un cliente 2.x contra un broker 3.x falla en el handshake inicial con el error `CVS-4002: Versión de protocolo no soportada`.

## 2. Conexión y autenticación

Toda la configuración se pasa al crear el objeto `CorvusConfig`. Las opciones comunes a todos los clientes oficiales (`bootstrap`, `acks`, `linger_ms`, etc.) están descritas en la guía de instalación; esta guía cubre solo lo específico de Python.

```python
from corvus import CorvusConfig

config = CorvusConfig(
    bootstrap="corvus-1:7401,corvus-2:7401,corvus-3:7401",
    tls=True,
    token_env="CORVUS_TOKEN",
)
```

- `token_env` indica el nombre de la variable de entorno que contiene el token. El cliente nunca acepta el token como texto literal en el código, para evitar que termine en un repositorio.
- `tls=True` exige que los puertos de `bootstrap` sean los de TLS (7401 por defecto). Si se indica `tls=True` contra el puerto 7400, la conexión se cierra durante el handshake.
- `ca_file` permite indicar un certificado de autoridad propio cuando el clúster usa una CA interna.

## 3. Productor

```python
from corvus import Producer

with Producer(config, delivery_timeout_ms=30000, enable_idempotence=True) as producer:
    future = producer.send("pagos.orden.creada", key=b"orden-123", value=payload)
    metadata = future.result()
    print(metadata.partition, metadata.offset)
```

Opciones propias del productor de Python:

| Opción | Valor por defecto | Descripción |
|---|---|---|
| `delivery_timeout_ms` | 120000 | Tiempo máximo total para que un mensaje quede confirmado, incluidos todos los reintentos. |
| `enable_idempotence` | true | El broker descarta los duplicados que generan los reintentos del mismo productor. |
| `max_in_flight` | 5 | Lotes enviados sin confirmar por conexión. Con idempotencia, el orden se mantiene hasta 5. |
| `buffer_memory_bytes` | 33554432 | Memoria total para mensajes pendientes de envío. |

`send()` no bloquea: devuelve un `DeliveryFuture`. Llamar a `future.result()` espera la confirmación según el nivel de `acks`. Para alto volumen se recomienda registrar un callback con `future.add_done_callback()` en lugar de esperar cada mensaje.

Si la memoria de `buffer_memory_bytes` se llena porque el broker no responde, `send()` bloquea hasta 60 segundos y después lanza `BufferExhaustedError`.

## 4. Consumidor

```python
from corvus import Consumer

consumer = Consumer(config, group="facturacion", topics=["pagos.orden.*"])
for message in consumer.poll_loop(timeout_ms=1000):
    procesar(message.value)
    consumer.commit(message)
```

- Las suscripciones aceptan comodines (`pagos.orden.*`), evaluados cada 5 minutos para detectar tópicos nuevos.
- `poll_loop()` maneja los rebalanceos del grupo: cuando se reasignan particiones, termina de entregar los mensajes ya leídos y llama al callback `on_revoke` antes de soltar las particiones.
- `consumer.commit(message)` confirma el offset de ese mensaje. Con `auto_commit=false` (el valor recomendado), un mensaje que no se confirmó se vuelve a entregar después de un rebalanceo o un reinicio.
- `max_poll_interval_ms` (por defecto 300000) es el tiempo máximo entre dos llamadas a `poll`. Si el procesamiento tarda más, el broker considera muerto al consumidor y rebalancea el grupo.

## 5. Excepciones

Todas las excepciones del cliente heredan de `CorvusError` y exponen el código del broker en el atributo `code` (por ejemplo `CVS-4030`).

| Excepción | Cuándo se lanza | ¿Reintentable? |
|---|---|---|
| `CorvusAuthError` | Token inválido, vencido o sin permisos (`CVS-4030`, `CVS-4031`). | No |
| `TopicNotFoundError` | El tópico no existe y la creación automática está desactivada (`CVS-4001`). | No |
| `MessageTooLargeError` | El mensaje supera `message.max_bytes` (`CVS-4013`). | No |
| `ThrottledError` | Se superó el límite de solicitudes (`CVS-4029`). | Sí, respetando `retry_after_ms` |
| `DeliveryTimeoutError` | El mensaje no se confirmó antes de `delivery_timeout_ms`. | Depende de la causa |
| `BufferExhaustedError` | Se llenó `buffer_memory_bytes` y pasaron 60 segundos. | Sí, cuando baje la carga |
| `RebalanceInProgressError` | Se intentó confirmar un offset durante un rebalanceo (`CVS-4091`). | Sí |

`DeliveryTimeoutError` no implica que el mensaje se haya perdido: puede haber llegado al broker sin que la confirmación vuelva a tiempo. Con `enable_idempotence=True`, reenviarlo con el mismo productor no genera duplicados. Con un productor nuevo, la aplicación debe tolerar duplicados.

Los errores `CVS-5xxx` temporales se reintentan dentro del cliente y nunca llegan a la aplicación como excepción, salvo que se agote `delivery_timeout_ms`.

## 6. Uso con asyncio

El paquete incluye `corvus.aio` con `AsyncProducer` y `AsyncConsumer`, que tienen la misma API pero con métodos `async`. No se deben compartir instancias entre event loops: cada loop necesita su propio productor.

```python
from corvus.aio import AsyncProducer

async with AsyncProducer(config) as producer:
    await producer.send("auditoria.eventos", value=evento)
```

## 7. Logs y diagnóstico

El cliente usa el logger estándar `corvus`. Con `logging.getLogger("corvus").setLevel(logging.DEBUG)` se registran las conexiones, los reintentos y los rebalanceos. La variable de entorno `CORVUS_CLIENT_TRACE=1` agrega el detalle de cada solicitud al broker; genera mucho volumen y solo debe activarse para diagnosticar un problema puntual.
