import logging

import uvicorn

from config.settings import EmbeddingServerSettings
from embedding_server.app import create_app
from logger import logger
from services.embedding.service import FastEmbedService

HOST: str = "0.0.0.0"
PORT: int = 8001
LOG_MODEL_LOADING: str = "Loading embedding model {name}, the first start downloads it, this can take a few minutes"
LOG_MODEL_LOADED: str = "Loaded embedding model {name}"


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings: EmbeddingServerSettings = EmbeddingServerSettings()
    logger.info(LOG_MODEL_LOADING.format(name=settings.embedding_model))
    embeddings: FastEmbedService = FastEmbedService(settings.embedding_model)
    logger.info(LOG_MODEL_LOADED.format(name=embeddings.name))
    uvicorn.run(create_app(embeddings), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
