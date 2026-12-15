import logging

from dotenv import load_dotenv
from pinecone import ServerlessSpec

from config import configure_logging, get_settings
from vectorstore import MODEL_TAG, check_model, get_client

logger = logging.getLogger(__name__)


def ensure_index() -> None:
    """Create the Serverless index if missing; if it exists, fail when its dimension differs from the embeddings."""
    settings = get_settings()
    pc = get_client()

    if not pc.has_index(settings.index_name):
        logger.info(
            "Creando el índice Serverless '%s' (dimensión %d, métrica %s, %s/%s)",
            settings.index_name,
            settings.embedding_dimension,
            settings.metric,
            settings.cloud,
            settings.region,
        )
        # create_index waits until the index is ready.
        pc.create_index(
            name=settings.index_name,
            dimension=settings.embedding_dimension,
            metric=settings.metric,
            spec=ServerlessSpec(cloud=settings.cloud, region=settings.region),
            tags={MODEL_TAG: settings.embedding_model},
        )
        logger.info("Índice '%s' creado y listo", settings.index_name)
        return

    description = pc.describe_index(settings.index_name)
    dimension = description.dimension
    # Upserting vectors of another size would be rejected, so the mismatch is reported up front.
    if dimension != settings.embedding_dimension:
        raise RuntimeError(
            f"Index '{settings.index_name}' has dimension {dimension} but the embeddings have "
            f"{settings.embedding_dimension}: use another INDEX_NAME or delete the index."
        )
    check_model(dict(description.tags or {}))
    logger.info("El índice '%s' ya existe con dimensión %d", settings.index_name, dimension)


if __name__ == "__main__":
    load_dotenv()
    configure_logging()
    ensure_index()
