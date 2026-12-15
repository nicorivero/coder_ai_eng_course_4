# coder_ai_eng_course_4

Pre-entrega 4 del Curso AI Engineer de Coderhouse: **sistema RAG escalable en la nube con Pinecone**.

Es un módulo de recuperación que hace tres cosas:

- Indexa documentación técnica en un índice **Pinecone Serverless**, con la metadata de cada fragmento (fuente, sección, categoría y etiquetas) y su texto.
- Recupera fragmentos con un **recuperador híbrido**: búsqueda léxica **BM25** y búsqueda vectorial combinadas en un `EnsembleRetriever` de LangChain.
- Mide la calidad de la recuperación con **Precision@5** y **Recall@5** sobre un golden set de preguntas.

Toma como base la [entrega 3](https://github.com/nicorivero/coder_ai_eng_course_3), un RAG local con ChromaDB. Reutiliza su configuración centralizada, el chunking por tokens, los ids `archivo#n` y el dataset de Corvus MQ. ChromaDB se reemplaza por Pinecone y se suma la búsqueda híbrida.

## Estructura del proyecto

| Archivo | Responsabilidad |
|---|---|
| `data/` | Dataset: manual técnico del producto ficticio **Corvus MQ** (8 archivos `.md` con front-matter). |
| `config.py` | Configuración centralizada (`Settings`): Pinecone, embeddings, chunking, retrieval y rutas, leída del `.env`. |
| `init_index.py` | Inicialización: crea el índice Serverless si no existe y valida la dimensión si ya existe. |
| `vectorstore.py` | Acceso a Pinecone y a los embeddings: upsert, vaciado del namespace, espera de consistencia y `PineconeRetriever`. |
| `ingest.py` | Pipeline de ingesta: carga, front-matter, chunking, metadata y subida a Pinecone. |
| `rag.py` | Clase `RAGSystem`: BM25 + Pinecone en un `EnsembleRetriever` que devuelve el top-5. |
| `evaluate.py` | Evaluación: Precision@5 y Recall@5 de las variantes vectorial, BM25 e híbrida sobre `golden_set.json`. |
| `golden_set.json` | Benchmark de 5 preguntas con el documento fuente esperado. |
| `tests/`, `pytest.ini` | Tests unitarios offline (sin red ni API keys). |
| `requirements-dev.txt` | Dependencias de ejecución más `pytest`. |
| `.env.example` | Variables de entorno necesarias. |

## Cómo funciona

```
                ┌──────────────────────────────── INGESTA (ingest.py) ─────────────────────────────────┐
 data/*.md ────►│ front-matter ──► chunking (600 tokens, overlap 80) ──► embeddings ──► upsert          │──► Pinecone
                │ (category, tags)   ids "archivo#n", page = sección      (1536 dim)    (texto en metadata)│    namespace
                └───────────────────────────────────────────────────────────────────────────────────────┘    "corvus-docs"

                ┌──────────────────────────────── CONSULTA (rag.py) ───────────────────────────────────┐
                │        ┌──► PineconeRetriever (similitud coseno, k=5) ──┐                              │
 pregunta ─────►│ ───────┤                                                ├──► EnsembleRetriever (RRF) ──► top-5
                │        └──► BM25Retriever (léxico, en memoria, k=5) ────┘    id_key="id", recorte a 5  │
                └───────────────────────────────────────────────────────────────────────────────────────┘
```

### 1. Dataset (`data/`)

El dataset es el manual de **Corvus MQ**, un message broker ficticio. Los cuatro documentos de la entrega 3 se conservan tal cual:

- arquitectura;
- instalación y configuración;
- operación y monitoreo;
- troubleshooting.

Se agregan cuatro documentos nuevos:

- cliente de Python;
- replicación entre regiones con Corvus Bridge;
- API de administración REST;
- notas de versión.

Un producto inventado garantiza que la evaluación mida al recuperador y no al conocimiento previo del modelo. Además, los documentos tienen muchos **términos técnicos y nombres propios**: códigos de error como `CVS-4031`, opciones como `delivery_timeout_ms`, nombres como `zstd` o `Corvus Bridge`. Son el caso para el que la consigna pide la búsqueda híbrida.

Cada archivo empieza con un front-matter YAML:

```yaml
---
category: troubleshooting
tags: [codigos de error, faq, diagnostico]
---
```

### 2. Infraestructura (`init_index.py`)

`ensure_index()` usa el SDK nativo de Pinecone:

- **Si el índice no existe**, lo crea en modo Serverless: `pc.create_index(name, dimension=1536, metric="cosine", spec=ServerlessSpec(cloud="aws", region="us-east-1"))`. La llamada espera a que el índice esté listo. `aws/us-east-1` es la región disponible en el plan gratuito (Starter).
- **Si ya existe**, compara su dimensión con la de los embeddings. Si no coinciden, falla con un mensaje claro antes de intentar subir nada. Es el error de dimensiones que advierte la consigna, por ejemplo subir vectores de 1536 dimensiones a un índice de 768.

Además, `OpenAIEmbeddings` se crea con `dimensions=EMBEDDING_DIMENSION`. Así, el tamaño de los vectores y el del índice salen del mismo valor de configuración.

### 3. Pipeline de ingesta (`ingest.py`)

1. **Carga**: `load_documents()` lee cada `.md`, separa el front-matter del cuerpo y crea un `Document` con la metadata `source`, `category` y `tags`.
2. **Chunking**: `split_documents()` usa `RecursiveCharacterTextSplitter.from_tiktoken_encoder()` con estos parámetros:
   - `chunk_size=600` y `chunk_overlap=80`, medidos en **tokens** (`cl100k_base`). El rango de 500 a 800 tokens que recomienda la consigna equilibra el contexto semántico de cada fragmento con la precisión del embedding.
   - Separadores de Markdown: el splitter corta primero por títulos, después por párrafos y por último por líneas. Estos separadores son expresiones regulares (por ejemplo `\n#{1,6} ` para los títulos), así que se pasa `is_separator_regex=True`. Sin ese flag, se interpretan como texto literal y no coinciden nunca, un error que tenía la entrega 3.
   - `page` es el **título de la sección** donde empieza cada fragmento. Markdown no tiene páginas, y la sección cumple la misma función. Se calcula a partir de `start_index`, la posición del fragmento en el documento, que se busca a mano con `find`. El `add_start_index` del splitter no sirve en este caso: resta el overlap medido en tokens a un largo medido en caracteres, y con chunks solapados devuelve `-1`. Se ignoran las líneas que empiezan con `#` dentro de los bloques de código, que son comentarios de bash y no títulos.
   - Cada fragmento recibe el id `archivo#n`, que también es el id del vector en Pinecone.
3. **Subida**: `ingest()` sigue estos pasos:
   - Llama a `ensure_index()`.
   - Vacía el namespace.
   - Genera los embeddings y hace el upsert en lotes de 100. Con `batch_size`, el SDK no lanza una excepción si falla un lote, así que `upsert_chunks()` revisa `has_errors` y falla de forma explícita.
   - Espera a que `describe_index_stats()` muestre la cantidad esperada de vectores. Pinecone tiene **consistencia eventual**, y sin esta espera una evaluación corrida justo después de la ingesta podría encontrar el índice incompleto.

La ingesta **siempre reconstruye el namespace completo**. Con 37 fragmentos, el costo de embeddings es despreciable, y así no quedan fragmentos huérfanos cuando un archivo se acorta o se elimina. Por eso se descartó la ingesta incremental de la entrega 3.

#### Esquema de cada vector

| Campo | Ejemplo | Para qué |
|---|---|---|
| `id` | `04_troubleshooting_faq.md#2` | Identidad estable del fragmento; es el mismo id que usa BM25. |
| `values` | 1536 floats | Embedding de `text-embedding-3-small`. |
| `metadata.text` | `### CVS-4031: Token inválido...` | **Texto original del fragmento.** La consulta devuelve el contenido sin consultar otra base de datos. |
| `metadata.source` | `04_troubleshooting_faq.md` | Archivo de origen; es la unidad de relevancia de la evaluación. |
| `metadata.page` | `CVS-4031: Token inválido o vencido` | Sección donde empieza el fragmento. |
| `metadata.category` | `troubleshooting` | Categoría del documento (front-matter); sirve para filtrar. |
| `metadata.tags` | `["codigos de error", "faq"]` | Etiquetas (lista de strings, tipo que Pinecone admite en filtros). |
| `metadata.start_index` | `1834` | Posición del fragmento dentro del documento. |

#### Namespace

Todos los vectores van al namespace `corvus-docs` (`PINECONE_NAMESPACE`). Si el mismo índice guarda otros datasets o clientes, cada uno usa su propio namespace. Así, una búsqueda solo recorre los vectores de su namespace y no mezcla resultados de otros conjuntos de datos.

### 4. Por qué el SDK nativo y no `PineconeVectorStore`

La consigna permite usar `PineconeVectorStore` de LangChain o el SDK nativo. Se usa el **SDK nativo (`pinecone` 11.x)** porque `langchain-pinecone` 0.2.13, la última versión publicada, exige Python `<3.14` y `pinecone<8`. No se puede instalar en Python 3.14, la versión de este entorno.

La integración con LangChain la hace `PineconeRetriever`, una subclase de `BaseRetriever` de pocas líneas:

1. Convierte la consulta en un embedding con el mismo `OpenAIEmbeddings` que la ingesta.
2. Llama a `index.query(top_k=5, namespace=..., include_metadata=True)`.
3. Arma cada `Document` con el texto guardado en la metadata.

Como es un retriever de LangChain, el `EnsembleRetriever` lo combina igual que a cualquier otro.

### 5. Recuperador híbrido (`rag.py`)

```python
from rag import RAGSystem

rag = RAGSystem()
docs = rag.retrieve("¿Qué significa el error CVS-4031?")         # híbrido, top-5
docs = rag.retrieve("¿Qué significa el error CVS-4031?", "bm25")  # o "vector"
```

`RAGSystem` encapsula un `EnsembleRetriever` que combina dos retrievers:

- **`PineconeRetriever`** (semántico): encuentra paráfrasis y preguntas formuladas con palabras distintas a las del documento.
- **`BM25Retriever`** (léxico): encuentra coincidencias exactas de términos poco frecuentes, como códigos de error, nombres de opciones o de productos. Los embeddings tienden a diluir estos términos.

El `EnsembleRetriever` fusiona las dos listas con **Reciprocal Rank Fusion** ponderado (pesos 0.5/0.5, configurables). Para que funcione bien hubo que resolver cuatro detalles:

- **Corpus de BM25**: BM25 trabaja en memoria, así que `RAGSystem` vuelve a dividir `data/` con el mismo `split_documents()` de la ingesta. Se obtienen exactamente los mismos fragmentos e ids que hay en Pinecone. Si se modifican los documentos, hay que volver a correr `ingest.py` para que los dos índices sigan alineados.
- **Deduplicación**: por defecto, `EnsembleRetriever` identifica los documentos por su `page_content`. Con `id_key="id"`, un fragmento que devuelven los dos retrievers se fusiona en un solo resultado y suma los puntajes de ambos, en lugar de aparecer dos veces.
- **Top-5**: el ensemble devuelve la unión de las dos listas, que puede tener hasta 10 elementos, porque no tiene parámetro `k`. Cada retriever pide 5 y el resultado fusionado se recorta a 5.
- **Tokenizador de BM25**: el tokenizador por defecto es `text.split()`, que deja `"CVS-4031?"` o `"¿Qué"` como tokens que nunca coinciden con el documento. `tokenize()` pasa el texto a minúsculas, le quita las tildes y extrae tokens con una expresión regular que **no parte los términos técnicos**: `cvs-4031`, `delivery_timeout_ms`, `3.4` y `pagos.orden.creada` quedan como un solo token.

Al crearse, `RAGSystem` verifica que el namespace tenga vectores. Si está vacío, falla con un mensaje que indica correr `ingest.py`.

### 6. Evaluación (`evaluate.py`)

`golden_set.json` tiene 5 preguntas con el formato que pide la consigna:

```json
{"pregunta": "¿Qué significa el error CVS-4031?", "documento_id_esperado": "04_troubleshooting_faq.md"}
```

Las preguntas mezclan dos tipos de consulta:

| # | Pregunta | Documento esperado | Tipo |
|---|---|---|---|
| 1 | ¿Qué significa el error CVS-4031? | `04_troubleshooting_faq.md` | Término exacto. En la entrega 3, la búsqueda vectorial no recuperó este fragmento con la versión corta de la pregunta. |
| 2 | ¿Qué excepción lanza el cliente de Python si un mensaje no se confirma antes de `delivery_timeout_ms`? | `05_cliente_python.md` | Término exacto. |
| 3 | Si se cae toda la región principal, ¿cómo paso el tráfico al clúster de la otra región? | `06_corvus_bridge.md` | Paráfrasis: no usa "failover" ni "Bridge". |
| 4 | ¿En qué versión se agregó la compresión zstd? | `08_notas_de_version.md` | Término exacto. |
| 5 | ¿Qué hago si un grupo de consumo acumula mucho atraso? | `03_operacion_monitoreo.md` | Paráfrasis. |

La relevancia se mide **por archivo**: un fragmento es relevante si su `source` es el documento esperado. Para cada pregunta y cada variante (`vector`, `bm25` e `hybrid`) se calcula:

- **Recall@5**: 1 si al menos uno de los 5 fragmentos recuperados viene del documento esperado; 0 si no. Responde si el documento correcto está entre los 5.
- **Precision@5**: cantidad de fragmentos recuperados del documento esperado, dividida por 5. Responde qué porcentaje de los 5 recuperados es útil.

El script imprime los fragmentos recuperados por cada variante, los promedios y un resumen.

## Instalación

Requiere Python 3.10 o superior. El proyecto se desarrolló con Python 3.14.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Completar el `.env`:

| Variable | Descripción |
|---|---|
| `PINECONE_API_KEY` | API key de Pinecone (consola de Pinecone → API Keys). |
| `OPENAI_API_KEY` | Para los embeddings, al indexar y al consultar. |
| `INDEX_NAME` | Nombre del índice Serverless. Si no existe, se crea. |
| `PINECONE_NAMESPACE` | Opcional; por defecto `corvus-docs`. |
| `EMBEDDING_MODEL` | Opcional; por defecto `text-embedding-3-small`. |
| `EMBEDDING_DIMENSION` | Opcional; por defecto `1536`. Debe coincidir con la dimensión del índice. |

El archivo `.env` está en `.gitignore`: las API keys nunca se suben al repositorio.

## Cómo replicar el índice

1. **Crear una cuenta y una API key** en [Pinecone](https://app.pinecone.io). Alcanza con el plan gratuito (Starter), que permite índices Serverless en `aws/us-east-1`.
2. **Completar el `.env`** como se indica en la sección anterior.
3. **Crear el índice**. El comando es idempotente: si el índice ya existe, solo valida la dimensión.

   ```powershell
   python init_index.py
   ```

4. **Indexar los documentos**. Este paso también crea el índice si hace falta, vacía el namespace, sube todos los fragmentos y espera a que Pinecone los refleje.

   ```powershell
   python ingest.py
   ```

5. **Evaluar**:

   ```powershell
   python evaluate.py
   ```

Para cambiar el modelo de embeddings por uno de otra dimensión (por ejemplo `text-embedding-3-large`, de 3072), hay que usar otro `INDEX_NAME` o borrar el índice desde la consola de Pinecone. `init_index.py` y `ingest.py` detectan el desajuste y fallan con un mensaje claro.

## Tests

```powershell
pip install -r requirements-dev.txt
pytest -v
```

La suite no hace llamadas de red ni necesita API keys. Reemplaza Pinecone y OpenAI por dobles locales: un índice falso, embeddings fijos y retrievers con documentos predefinidos.

| Archivo | Qué cubre |
|---|---|
| `tests/test_ingest.py` | Front-matter, detección de títulos (ignora los `#` dentro de bloques de código), carga de `.md` y chunking. El chunking incluye dos tests de regresión para los errores encontrados: que corte por títulos de Markdown (`is_separator_regex`) y que el `start_index` sea correcto aunque los fragmentos se solapen. |
| `tests/test_rag.py` | El tokenizador de BM25, la fusión por `id_key` del `EnsembleRetriever` y que `RAGSystem.retrieve` recorte a k, respete el modo y rechace consultas vacías. |
| `tests/test_vectorstore.py` | `PineconeRetriever`: los parámetros de la consulta y cómo arma cada `Document` desde la metadata; además, la limpieza de la metadata antes del upsert. |
| `tests/test_evaluate.py` | Cálculo de Precision@k y Recall@k, y validación del golden set. |

## Resultados

Corrida real con Pinecone Serverless (`aws/us-east-1`), `text-embedding-3-small` (1536 dimensiones) y pesos 0.5/0.5.

### Índice e ingesta

```
INFO __main__: Creando el índice Serverless 'corvus-rag' (dimensión 1536, métrica cosine, aws/us-east-1)
INFO __main__: Índice 'corvus-rag' creado y listo
# Segunda ejecución de init_index.py: el índice ya existe y se valida la dimensión
INFO __main__: El índice 'corvus-rag' ya existe con dimensión 1536
# ingest.py
INFO init_index: El índice 'corvus-rag' ya existe con dimensión 1536
INFO __main__: Ingesta completa: 8 documentos, 37 fragmentos en el índice 'corvus-rag' (namespace 'corvus-docs')
```

La ingesta se corrió dos veces seguidas. En la segunda, el namespace ya tenía los 37 vectores: se vació, se esperó a que el conteo llegara a 0 y se volvieron a subir. El resultado final fue el mismo.

### Métricas (`python evaluate.py`)

| # | Documento esperado | Vectorial P@5 / R@5 | BM25 P@5 / R@5 | **Híbrida P@5 / R@5** |
|---|---|---|---|---|
| 1 | `04_troubleshooting_faq.md` (CVS-4031) | 0.60 / 1 | 0.20 / 1 | **0.60 / 1** |
| 2 | `05_cliente_python.md` (`delivery_timeout_ms`) | 0.40 / 1 | 0.60 / 1 | **0.60 / 1** |
| 3 | `06_corvus_bridge.md` (caída de región) | 0.60 / 1 | 0.80 / 1 | **0.80 / 1** |
| 4 | `08_notas_de_version.md` (zstd) | 0.60 / 1 | 0.20 / 1 | **0.60 / 1** |
| 5 | `03_operacion_monitoreo.md` (atraso de consumo) | 0.00 / 0 | 0.20 / 1 | **0.20 / 1** |

```
=== Promedios ===
modo       Precision@5    Recall@5
hybrid            0.56        1.00
vector            0.44        0.80
bm25              0.40        1.00

Resumen: la búsqueda híbrida obtuvo Precision@5=0.56 y Recall@5=1.00; mejor resultado (precision, recall): hybrid.
```

### Análisis

- **La búsqueda híbrida es la mejor variante en las dos métricas.** Precision@5 sube de 0.44 (vectorial) y 0.40 (BM25) a 0.56. Recall@5 llega a 1.00: el documento correcto aparece entre los 5 recuperados en las 5 preguntas. En ninguna pregunta la híbrida queda por debajo de la mejor de las otras dos variantes.
- **Las dos búsquedas se complementan.**
  - En las preguntas 2 y 3, BM25 supera a la búsqueda vectorial, porque los términos de la pregunta, como `delivery_timeout_ms`, aparecen casi solo en el documento esperado. La híbrida conserva esa precisión.
  - En las preguntas 1 y 4, BM25 trae ruido (0.20) y la parte vectorial lo compensa.
- **La pregunta 5 es el caso que justifica el enfoque híbrido.** La búsqueda vectorial falla por completo (R@5 = 0): la pregunta habla de un grupo de consumo "atrasado", y los embeddings la acercan a los fragmentos sobre grupos de consumo del cliente de Python, la API REST y el troubleshooting. BM25 encuentra `03_operacion_monitoreo.md#2`, la sección "Atraso de consumo elevado", y la fusión lo mantiene en el top-5. La precisión sigue baja (0.20) porque solo ese fragmento del documento trata el tema.
- **El caso `CVS-4031` de la entrega 3 ya no falla con la búsqueda vectorial.** Con el chunking nuevo (cortes por título, ahora sí activos), la sección de `CVS-4031` queda en un fragmento que empieza en `CVS-4030` y la búsqueda vectorial lo recupera en el puesto 2. En esta pregunta BM25 rinde poco: `CVS-4031` también aparece en el cliente de Python (tabla de excepciones) y en las notas de versión (LDAP), y palabras comunes como "error" o "significa" suman puntaje a fragmentos que no tienen que ver.

### Experimento: stopwords en español en BM25

Se probó si filtrar *stopwords* en el tokenizador de BM25 mejora los resultados. La lista tiene unas 90 palabras vacías comunes del español: artículos, preposiciones, pronombres y formas de "ser" y "tener". Ninguna se eligió mirando las preguntas del golden set. El resto de la evaluación quedó igual: mismo índice, mismos pesos 0.5/0.5 y mismo golden set.

| Variante | Sin stopwords (P@5 / R@5) | Con stopwords (P@5 / R@5) |
|---|---|---|
| Híbrida | **0.56** / 1.00 | 0.52 / 1.00 |
| Vectorial | 0.44 / 0.80 | 0.44 / 0.80 |
| BM25 | 0.40 / 1.00 | **0.44** / 1.00 |

- **Pregunta 5:** BM25 sube de 0.20 a 0.40. Sin "que", "si", "un", "de" ni "mucho", pesan más "grupo", "consumo" y "atraso", y entra un segundo fragmento de `03_operacion_monitoreo.md`. La híbrida no cambia (0.20), porque ese fragmento queda en el puesto 5 de BM25, la búsqueda vectorial no lo trae y no llega al top-5 de la fusión.
- **Pregunta 3:** BM25 mantiene 0.80, pero `06_corvus_bridge.md#1` baja al puesto 5 y entra `08_notas_de_version.md#0`. En la fusión, ese fragmento queda fuera del top-5 y la híbrida baja de 0.80 a 0.60.
- **Pregunta 1:** no mejora. El ruido no viene de las stopwords: "significa" y "error" se mantienen, y `CVS-4031` aparece en tres documentos.

**Conclusión:** el filtro **no se incorporó**. Mejora un poco a BM25 por sí solo, pero empeora un poco la búsqueda híbrida, que es la que usa `RAGSystem`, y Recall@5 no cambia en ninguna variante. Además, cada diferencia de ±0.04 en los promedios equivale a un solo fragmento en una sola pregunta: con 5 preguntas no se puede afirmar que el filtro ayude ni que perjudique. Para decidir este tipo de ajustes, y también los pesos del ensemble (por ejemplo 0.6 vectorial / 0.4 BM25), hace falta un golden set más grande, que se puede evaluar con el mismo `evaluate.py`.
