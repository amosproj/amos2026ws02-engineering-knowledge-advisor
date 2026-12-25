import logging
import os

import uvicorn

from config.embedding import EMBEDDING_MODEL
from embedding_server.app import create_app
from logger import logger
from services.embedding.service import FastEmbedService

HOST: str = "0.0.0.0"
PORT: int = 8001
LOG_MODEL_LOADING: str = "Loading embedding model {name}"
LOG_MODEL_LOADED: str = "Loaded embedding model {name}"


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info(LOG_MODEL_LOADING.format(name=EMBEDDING_MODEL))
    embeddings: FastEmbedService = FastEmbedService()
    logger.info(LOG_MODEL_LOADED.format(name=embeddings.name))
    uvicorn.run(create_app(embeddings), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
