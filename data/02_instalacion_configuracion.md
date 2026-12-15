---
category: instalacion
tags: [requisitos, puertos, configuracion, tls, tokens, corvusctl]
---

# Corvus MQ: Instalación y configuración

Versión del documento: 3.4 · Producto: Corvus MQ 3.x · Fabricante: Atalaya Systems

## 1. Requisitos

### 1.1 Sistema operativo

Corvus MQ 3.x está soportado en las siguientes plataformas de 64 bits:

- Ubuntu Server 22.04 y 24.04 LTS.
- Red Hat Enterprise Linux 9 y derivados compatibles (Rocky Linux 9, AlmaLinux 9).
- Debian 12.

No hay soporte oficial para Windows ni macOS en producción. Para desarrollo local se ofrece una imagen de contenedor que puede ejecutarse en cualquier sistema con un motor de contenedores compatible con OCI.

### 1.2 Hardware mínimo por nodo

| Recurso | Desarrollo | Producción |
|---|---|---|
| CPU | 2 vCPU | 8 vCPU |
| Memoria | 4 GB | 32 GB |
| Disco de datos | 20 GB | 500 GB SSD dedicado |
| Red | 1 Gbps | 10 Gbps |

La memoria es importante porque Corvus MQ usa la caché de páginas del sistema operativo para servir lecturas recientes sin ir a disco. Atalaya recomienda que el heap del broker no supere el 25% de la memoria total del nodo, dejando el resto para la caché del sistema.

### 1.3 Puertos

Corvus MQ usa los siguientes puertos TCP por defecto:

| Puerto | Uso | Parámetro |
|---|---|---|
| 7400 | Conexiones de clientes (productores y consumidores) | `listener.client_port` |
| 7401 | Conexiones de clientes con TLS | `listener.client_tls_port` |
| 7410 | Comunicación entre nodos y consenso Raft | `cluster.port` |
| 7480 | Consola web y API de administración HTTP | `admin.port` |
| 9464 | Exportador de métricas Prometheus | `metrics.port` |

El puerto 7410 solo debe ser accesible entre los nodos del clúster. Exponerlo a otras redes es un riesgo de seguridad, ya que por ese puerto se intercambian metadatos y votos del protocolo Raft.

## 2. Instalación

### 2.1 Instalación con paquetes

Atalaya publica paquetes `.deb` y `.rpm` en su repositorio oficial. En Ubuntu o Debian:

```bash
curl -fsSL https://packages.atalaya.example/corvus/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/corvus.gpg
echo "deb [signed-by=/usr/share/keyrings/corvus.gpg] https://packages.atalaya.example/corvus/apt stable main" | sudo tee /etc/apt/sources.list.d/corvus.list
sudo apt update
sudo apt install corvus-mq
```

En RHEL y derivados:

```bash
sudo dnf config-manager --add-repo https://packages.atalaya.example/corvus/rpm/corvus.repo
sudo dnf install corvus-mq
```

El paquete crea el usuario de sistema `corvus`, los directorios `/etc/corvus`, `/var/lib/corvus` y `/var/log/corvus`, y la unidad de systemd `corvus.service`.

### 2.2 Instalación con contenedores

Para entornos de desarrollo se puede levantar un nodo único con la imagen oficial:

```bash
docker run -d --name corvus \
  -p 7400:7400 -p 7480:7480 \
  -e CORVUS_MODE=standalone \
  -v corvus-data:/var/lib/corvus/data \
  atalaya/corvus-mq:3.4
```

La variable `CORVUS_MODE=standalone` arranca el broker sin consenso Raft, con factor de replicación 1. Este modo **no** debe usarse en producción.

### 2.3 Arranque del servicio

Después de la instalación con paquetes:

```bash
sudo systemctl enable corvus
sudo systemctl start corvus
sudo systemctl status corvus
```

Los logs del servicio se escriben en `/var/log/corvus/broker.log` y también pueden consultarse con `journalctl -u corvus`.

## 3. Archivo de configuración

La configuración principal está en `/etc/corvus/corvus.toml`. Los cambios en este archivo requieren reiniciar el nodo, salvo los parámetros marcados como dinámicos, que pueden modificarse en caliente con `corvusctl config set`.

### 3.1 Ejemplo mínimo para un clúster de tres nodos

```toml
[node]
id = 1
name = "corvus-01"
data_dir = "/var/lib/corvus/data"

[listener]
client_port = 7400
client_tls_port = 7401

[cluster]
port = 7410
seeds = ["corvus-01:7410", "corvus-02:7410", "corvus-03:7410"]

[admin]
port = 7480

[metrics]
port = 9464
```

Cada nodo debe tener un `node.id` único y entero entre 1 y 255. El identificador no puede cambiarse después del primer arranque: el nodo lo registra en los metadatos del clúster y un cambio posterior provoca el error `CVS-5002` al intentar unirse.

### 3.2 Parámetros principales

| Parámetro | Valor por defecto | Dinámico | Descripción |
|---|---|---|---|
| `message.max_bytes` | 1048576 (1 MB) | Sí | Tamaño máximo del cuerpo de un mensaje. Máximo permitido: 8 MB. |
| `topic.default_partitions` | 6 | Sí | Particiones de los tópicos creados sin especificar este valor. |
| `topic.default_replication` | 3 | Sí | Factor de replicación por defecto. |
| `topic.auto_create` | false | Sí | Si está en `true`, un tópico se crea automáticamente al primer `publish`. |
| `replica.lag_max_ms` | 10000 | Sí | Atraso máximo para que una réplica se considere sincronizada. |
| `segment.max_bytes` | 268435456 (256 MB) | No | Tamaño al que se cierra un segmento. |
| `segment.max_age_ms` | 3600000 (1 hora) | No | Antigüedad a la que se cierra un segmento. |
| `retention.ms` | 604800000 (7 días) | Sí | Retención por tiempo por defecto. |
| `consumer.session_timeout_ms` | 30000 | Sí | Tiempo sin heartbeats tras el cual un consumidor se considera caído. |
| `consumer.max_redeliveries` | 5 | Sí | Rechazos antes de enviar un mensaje a la DLQ. |
| `heap.max_mb` | 4096 | No | Tamaño máximo del heap del broker. |
| `tls.enabled` | false | No | Habilita TLS en los listeners (en Enterprise es siempre `true`). |

Atalaya recomienda dejar `topic.auto_create` en `false` en producción para evitar que errores de tipeo en el nombre del tópico creen tópicos nuevos sin control.

### 3.3 Variables de entorno

Cualquier parámetro puede sobrescribirse con una variable de entorno que tenga el prefijo `CORVUS_`, el nombre en mayúsculas y los puntos reemplazados por guiones bajos dobles. Por ejemplo, `message.max_bytes` se sobrescribe con `CORVUS_MESSAGE__MAX_BYTES`. Las variables de entorno tienen prioridad sobre el archivo `corvus.toml`.

## 4. Configuración de TLS

Para habilitar TLS en Community se necesitan un certificado y su clave privada en formato PEM:

```toml
[tls]
enabled = true
cert_file = "/etc/corvus/tls/server.crt"
key_file = "/etc/corvus/tls/server.key"
ca_file = "/etc/corvus/tls/ca.crt"
min_version = "1.3"
```

Si `ca_file` está definido, el broker exige certificados de cliente (TLS mutuo). Los archivos deben pertenecer al usuario `corvus` y tener permisos `600`; si los permisos son más abiertos, el broker se niega a arrancar y registra el error `CVS-5010`.

## 5. Tokens de acceso

En `/etc/corvus/tokens.yaml` se definen los tokens estáticos de las aplicaciones:

```yaml
tokens:
  - name: servicio-pagos
    token_sha256: "<hash SHA-256 del token>"
    acl:
      - topic: "pagos.*"
        operations: [publish, consume]
  - name: servicio-reportes
    token_sha256: "<hash SHA-256 del token>"
    acl:
      - topic: "pagos.orden.*"
        operations: [consume]
```

En el archivo se guarda solo el hash SHA-256 del token, nunca el valor en texto plano. Los cambios en `tokens.yaml` se recargan automáticamente cada 60 segundos, sin reiniciar el broker.

## 6. Herramienta corvusctl

`corvusctl` se instala junto con el broker y se conecta por defecto a `http://localhost:7480`. Para administrar otro nodo se usa el flag `--server`.

Comandos frecuentes:

```bash
# Crear un tópico con 12 particiones y factor de replicación 3
corvusctl topic create pagos.orden.creada --partitions 12 --replication 3

# Aumentar particiones (no se pueden reducir)
corvusctl topic alter pagos.orden.creada --partitions 24

# Ver la configuración efectiva de un tópico
corvusctl topic describe pagos.orden.creada

# Cambiar un parámetro dinámico en todo el clúster
corvusctl config set retention.ms 259200000 --scope cluster

# Listar grupos de consumo y su atraso
corvusctl group list --with-lag

# Reiniciar el offset de un grupo al inicio de un tópico
corvusctl group reset-offsets reportes --topic pagos.orden.creada --to-earliest
```

Para reiniciar offsets, el grupo de consumo debe estar inactivo, sin consumidores conectados. Si hay consumidores activos, el comando falla con el error `CVS-4090`.

## 7. Cliente oficial

Atalaya mantiene clientes oficiales para Python (`corvus-client`), Java (`com.atalaya:corvus-client`) y Go (`github.com/atalaya/corvus-go`). Todos comparten las mismas opciones de configuración:

| Opción | Valor por defecto | Descripción |
|---|---|---|
| `bootstrap` | `localhost:7400` | Lista de nodos a los que conectarse inicialmente. |
| `acks` | `quorum` | Nivel de confirmación de escrituras. |
| `linger_ms` | 5 | Tiempo que el productor espera para agrupar mensajes en un lote. |
| `batch_max_bytes` | 65536 | Tamaño máximo de un lote de envío. |
| `request_timeout_ms` | 15000 | Tiempo máximo de espera de una respuesta del broker. |
| `auto_commit` | false | Si está en `true`, los offsets se confirman automáticamente cada 5 segundos. |

Se recomienda mantener `auto_commit` en `false` y confirmar el offset recién después de procesar el mensaje, para no perder mensajes ante una caída del consumidor.
