import asyncio
import random
from collections.abc import AsyncGenerator, Awaitable, Callable
from functools import partial

from fastapi import Request
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config.settings import Settings
from logger import logger
from services import (
    EmbeddingService,
    HarnessService,
    LLMService,
    RecordNavigator,
)
from services.catalog import CatalogService
from services.embedding.http_service import HttpEmbeddingService
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.harness.navigation import DefaultRecordNavigator
from services.harness.registry import DefaultToolRegistry
from services.harness.service import AgentHarness
from services.harness.tools.get_knowledge_tool import GetKnowledgeTool
from services.harness.tools.get_machines_tool import GetMachinesTool
from services.harness.tools.get_record_tool import GetRecordTool
from services.harness.tools.retrieve_facts_tool import RetrieveFactsTool
from services.llm.service import ConfiguredLLMService
from services.ograg.ontology import ClassName, Ontology
from services.ograg.service import OgRagService
from services.postgres.index_queue import PgIndexQueue
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import (
    create_conflict_error,
    get_retried_condition,
)
from services.postgres.upload_store import PgUploadStore
from services.postgres.vector_store import PgVectorStore
from services.s3 import S3ObjectStorage

ERROR_NO_DATABASE_URL: str = "API_DATABASE_URL is not set"
LOG_ONTOLOGY: str = "Loaded ontology {path} version {version}"
LOG_WRITE_RETRIED: str = (
    "Write retried after {condition} (attempt {attempt} of {attempts})"
)
WRITE_ATTEMPTS: int = 3
SERIALIZABLE: str = "SERIALIZABLE"
READ_COMMITTED: str = "READ COMMITTED"
# of every write and of the tests
ISOLATION_LEVEL: str = SERIALIZABLE
RETRY_PAUSE_SECONDS: tuple[float, float] = (0.05, 0.2)


def get_database_url(settings: Settings) -> str:
    """
    Raises:
        ValueError: ``API_DATABASE_URL`` is not set.
    """
    if settings.database_url is None:
        raise ValueError(ERROR_NO_DATABASE_URL)
    return settings.database_url.get_secret_value()


def create_engine(settings: Settings) -> AsyncEngine:
    """The app's async engine. One per process.

    Its transactions are serializable: of two concurrent writes that would make each other's checks wrong, one fails
    with a serialization failure, which ``run_write`` retries.

    Raises:
        ValueError: ``API_DATABASE_URL`` is not set.
    """
    return create_async_engine(
        get_database_url(settings), pool_pre_ping=True, isolation_level=ISOLATION_LEVEL
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def create_read_committed_sessionmaker(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Sessions on ``engine`` in READ COMMITTED, for the indexer.

    A round reads many records, so serializable reads would make most concurrent writes retry.
    The round needs no such check: a record written meanwhile is queued again, and a record deleted meanwhile fails a foreign key.
    """
    return create_sessionmaker(engine.execution_options(isolation_level=READ_COMMITTED))


def create_read_only_sessionmaker(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Read-only sessions on ``engine`` in READ COMMITTED, for GET requests and the reads of the worker's cleanup.

    They take no predicate locks, so a long read neither fails nor makes concurrent writes retry.
    """
    return create_sessionmaker(
        engine.execution_options(
            isolation_level=READ_COMMITTED, postgresql_readonly=True
        )
    )


async def get_session(request: Request) -> AsyncGenerator[AsyncSession]:
    """Request's read-only unit of work, an ``AsyncSession`` inside ``session.begin()``. Writes go through ``run_write``.

    Commits when route returns, rolls back when it raises.
    Use with ``Depends(get_session)``.
    """
    sessions: async_sessionmaker[AsyncSession] = request.app.state.read_sessions
    async with sessions() as session, session.begin():
        yield session


def get_sessions(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.sessions


async def run_write[T](
    sessions: async_sessionmaker[AsyncSession],
    work: Callable[[AsyncSession], Awaitable[T]],
    attempts: int = WRITE_ATTEMPTS,
) -> T:
    """Runs ``work`` in a session inside ``session.begin()`` and commits, the unit of work of a write request.

    A deadlock or serialization failure, also of the commit, rolls back and runs ``work`` again in a fresh session,
    up to ``attempts`` times. ``work`` must not have effects outside the database.
    The last such failure is raised as a ``ConflictError``, every other error as it is.
    """
    attempt: int = 1
    while True:
        try:
            async with sessions() as session, session.begin():
                return await work(session)
        except Exception as exc:
            condition: str | None = get_retried_condition(exc)
            if condition is None:
                raise
            if attempt >= attempts:
                if isinstance(exc, DBAPIError):
                    raise create_conflict_error(exc, condition) from exc
                raise
            logger.warning(
                LOG_WRITE_RETRIED.format(
                    condition=condition, attempt=attempt, attempts=attempts
                )
            )
        await asyncio.sleep(random.uniform(*RETRY_PAUSE_SECONDS))
        attempt += 1


def create_ograg_service(
    settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> OgRagService:
    """The record service, enqueueing written records for the derived knowledge index.

    Raises:
        OSError, json.JSONDecodeError, OntologyError: the ontology cannot be read or is malformed.
    """
    ontology: Ontology = Ontology.load(settings.ontology_path)
    store: PgRecordStore = PgRecordStore(
        sessions,
        identity_property_names=ontology.get_identity_property_names(),
    )
    logger.info(
        LOG_ONTOLOGY.format(path=settings.ontology_path, version=ontology.version)
    )
    return OgRagService(ontology, store, PgIndexQueue(sessions))


def create_knowledge_index(
    sessions: async_sessionmaker[AsyncSession],
    ontology: Ontology,
    store: PgRecordStore,
    queue: PgIndexQueue,
    embeddings: EmbeddingService,
) -> PgKnowledgeIndex:
    """The knowledge index on Postgres, embedding with ``embeddings``."""
    return PgKnowledgeIndex(
        sessions,
        ontology,
        store,
        PgGraphStore(sessions),
        PgVectorStore(sessions),
        embeddings,
        queue,
    )


def create_embedding_service(settings: Settings) -> HttpEmbeddingService:
    """The client of the embedding service, which holds the loaded model. One per process."""
    return HttpEmbeddingService(settings.embedding_service_url)


def create_catalog_service(settings: Settings, ograg: OgRagService) -> CatalogService:
    """The catalog on ``ograg``, with the upload state in Postgres and the files in S3. One per process."""
    return CatalogService(
        ograg,
        PgUploadStore(),
        S3ObjectStorage(settings),
    )


def create_llm_service(settings: Settings) -> LLMService:
    """The LLM service. One per process."""
    return ConfiguredLLMService(settings)


def create_harness_service(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    llm: LLMService,
    ograg: OgRagService,
    embeddings: EmbeddingService,
) -> HarnessService:
    """The agent harness for chat answers, with its tools. One per process."""
    navigator: RecordNavigator = DefaultRecordNavigator(ograg.store, ograg.ontology)
    index: PgKnowledgeIndex = create_knowledge_index(
        sessions,
        ograg.ontology,
        PgRecordStore(
            sessions,
            identity_property_names=ograg.ontology.get_identity_property_names(),
        ),
        PgIndexQueue(sessions),
        embeddings,
    )
    return AgentHarness(
        llm,
        DefaultToolRegistry(
            [
                RetrieveFactsTool(
                    partial(index.retrieve_facts, settings=settings.search),
                    index.is_index_complete,
                ),
                GetRecordTool(ograg.get_record),
                GetKnowledgeTool(
                    navigator.get_knowledge,
                    ograg.ontology.get_searched_literal_names(ClassName.KNOWLEDGE_ITEM),
                ),
                GetMachinesTool(
                    navigator.get_machines,
                    ograg.ontology.get_searched_literal_names(ClassName.MACHINE),
                ),
            ]
        ),
    )
