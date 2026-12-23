from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Coroutine, Sequence
from datetime import datetime

from sqlalchemy import Row, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from config.settings import IndexerSettings
from db.names import WorkerTask
from logger import logger
from services import GraphStore, QueueEntry, Tx
from services.graph.knowledge_index import PgKnowledgeIndex
from services.postgres.index_queue import PgIndexQueue
from services.postgres.owners import get_lead_takeover, get_lead_touch, get_leader_pid
from services.postgres.transaction import (
    DEADLOCK_DETECTED,
    FOREIGN_KEY_VIOLATION,
    get_condition,
    get_transaction,
)
from services.postgres.vector_store import PgVectorStore
from worker import pause_worker
from worker.indexing.errors import LeadLostError

# below the worker's heartbeat stale time
BEAT_SECONDS: float = 10
LEAD_STALL_SECONDS: float = 300
STALL_REPORT_SECONDS: float = 60

# a record changed while it was indexed: the next round reads it again
CHANGED_SQLSTATES: tuple[str, ...] = (FOREIGN_KEY_VIOLATION, DEADLOCK_DETECTED)

ERROR_LEAD_LOST: str = "this worker no longer leads the indexer"

LOG_RECORD_FAILED: str = "Indexing record {record_id} failed: {error}. It is tried again in {seconds:g} seconds."
LOG_RECORD_FAILED_AGAIN: str = "Indexing record {record_id} failed again: {error}"
LOG_RECORD_CHANGED: str = "Record {record_id} changed while it was indexed ({condition}). It is indexed again in the next round."
LOG_ROUND_FAILED: str = "Index round failed, trying again in {seconds:.0f} s"
LOG_INDEX_LAG: str = (
    "Index queue: {count} records waiting, oldest since {seconds:.0f} s"
)
LOG_PRUNED: str = "Pruned {nodes} unused hypernodes and {vectors} unused vectors"
LOG_LEAD_TAKEN: str = "This worker runs the indexer"
LOG_INDEX_REBUILT: str = (
    "Search index is rebuilt: embedding model {old_model} -> {model},"
    " {old_dimensions} -> {dimensions} dimensions, {count} records are queued"
)
LOG_LEAD_LOST: str = "This worker lost the indexer lead, it tries to take it again"
LOG_LEADER_STALLED: str = (
    "Search index is not being updated: worker {pid} holds the indexer lead"
    " but the oldest record has waited {seconds:.0f} s"
)


class Indexer:
    """Rebuilds the facts of queued records and removes exactly the rows it indexed.

    Attributes:
        leader_pid: database backend that holds the lead for this indexer, ``None`` without the lead.
    """

    def __init__(
        self,
        queue: PgIndexQueue,
        index: PgKnowledgeIndex,
        graph: GraphStore,
        vectors: PgVectorStore,
        settings: IndexerSettings,
        model_name: str,
        dimensions: int,
        clock: Callable[[], float] = time.monotonic,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """
        Args:
            queue: queue of the records to index.
            index: builds and stores the facts.
            graph: pruned of unused hypernodes.
            vectors: pruned of unused vectors.
            model_name: name of the configured embedding model, as stored with each vector.
            dimensions: vector size of the configured embedding model.
            clock: seconds for the stalled leader report and the prune times.
            beat: tells the worker's heartbeat that the indexer is alive.
        """
        self.queue: PgIndexQueue = queue
        self.index: PgKnowledgeIndex = index
        self.graph: GraphStore = graph
        self.vectors: PgVectorStore = vectors
        self.settings: IndexerSettings = settings
        self.model_name: str = model_name
        self.dimensions: int = dimensions
        self.clock: Callable[[], float] = clock
        self.beat: Callable[[], None] = beat
        self.leader_pid: int | None = None
        self._leader_started: datetime | None = None
        self._leader: AsyncConnection | None = None
        self._stall_reported_at: float | None = None
        # the oldest untried row a follower saw, and when it first saw it as oldest
        self._oldest_id: int | None = None
        self._oldest_seen_at: float = 0.0
        self._next_prune: float = 0.0

    @property
    def is_leading(self) -> bool:
        return self._leader is not None

    async def take_lead(self, engine: AsyncEngine) -> bool:
        """Takes the lead if no other worker holds it, then runs ``start``. Returns whether this worker leads."""
        connection: AsyncConnection = await engine.connect()
        try:
            # no transaction stays open on the connection while it leads
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            # a plain read first: the takeover would wait while the leader writes, as it locks the lead row
            if await connection.scalar(get_leader_pid(WorkerTask.INDEXER)) is not None:
                await connection.close()
                return False
            lead: Row[int, datetime] | None = (
                await connection.execute(get_lead_takeover(WorkerTask.INDEXER))
            ).first()
            if lead is None:
                await connection.close()
                return False
            self._leader = connection
            self.leader_pid, self._leader_started = lead
            await self.start_leading()
        except BaseException:
            await _discard_connection(connection)
            self._leader = self.leader_pid = self._leader_started = None
            raise
        logger.info(LOG_LEAD_TAKEN)
        return True

    async def has_lead(self) -> bool:
        """Whether the connection holding the lead still answers."""
        if self._leader is None:
            return False
        try:
            await self._leader.scalar(select(1))
        except (SQLAlchemyError, OSError):
            return False
        return True

    async def drop_lead(self) -> None:
        # the oldest row seen before the lead says nothing about the next leader
        self._oldest_id = self._stall_reported_at = None
        if self._leader is not None:
            connection: AsyncConnection = self._leader
            self._leader = self.leader_pid = self._leader_started = None
            await _discard_connection(connection)

    async def start_leading(self) -> None:
        """Rebuilds the index if the embedding model or vector size changed.

        Raises:
            LeadLostError: this worker no longer leads. Nothing is changed.
        """
        await self._beat_while(self._migrate_vectors())

    async def run_round(self) -> int:
        """Indexes the records of the oldest queue rows one at a time and returns the count of records indexed.

        Raises:
            LeadLostError: the lead was lost before the facts of a record were written. Its rows stay.
        """
        entries: list[QueueEntry] = await self.queue.claim_entries(
            self.settings.batch_size
        )
        record_ids = list(dict.fromkeys(entry.record_id for entry in entries))
        indexed: int = 0
        for record_id in record_ids:
            self.beat()
            record_entries: list[QueueEntry] = _get_record_entries(entries, record_id)
            entry_ids: list[int] = [entry.id for entry in record_entries]
            try:
                await self._beat_while(
                    self.index.index_records([record_id], check_lead=self._check_lead)
                )
            except LeadLostError:
                raise
            except Exception as error:
                condition: str | None = get_condition(error, CHANGED_SQLSTATES)
                if condition is not None:
                    logger.info(
                        LOG_RECORD_CHANGED.format(
                            record_id=record_id, condition=condition
                        )
                    )
                    continue
                message: str = _describe_error(error)
                if all(entry.last_error == message for entry in record_entries):
                    logger.debug(
                        LOG_RECORD_FAILED_AGAIN.format(
                            record_id=record_id, error=message
                        )
                    )
                else:
                    logger.exception(
                        LOG_RECORD_FAILED.format(
                            record_id=record_id,
                            error=message,
                            seconds=self.settings.retry_seconds,
                        )
                    )
                await self.queue.record_error(
                    entry_ids, message, self.settings.retry_seconds
                )
                continue
            await self.queue.remove_entries(entry_ids)
            indexed += 1
        if indexed:
            await self._log_lag()
        return indexed

    async def run_upkeep(self) -> None:
        """Prunes when due and no queue row waits for its first try."""
        now: float = self.clock()
        if now < self._next_prune or await self.queue.has_pending():
            return
        await self.prune_index()
        self._next_prune = now + self.settings.prune_interval_seconds

    async def prune_index(self) -> None:
        """Deletes hypernodes no fact uses, then vectors no hypernode uses, after a lead check as for the facts.

        Raises:
            LeadLostError: this worker no longer leads. Nothing is pruned.
        """
        nodes: int
        vectors: int
        nodes, vectors = await self._beat_while(self._prune_after_lead_check())
        if nodes or vectors:
            logger.info(LOG_PRUNED.format(nodes=nodes, vectors=vectors))

    async def report_stalled_leader(self) -> None:
        """Logs ``LOG_LEADER_STALLED`` when the same untried row stayed the oldest for ``LEAD_STALL_SECONDS``.

        Called by a worker without the lead. Logs once, then at most every ``STALL_REPORT_SECONDS``.
        """
        oldest_id: int | None = await self.queue.get_oldest_pending_id()
        now: float = self.clock()
        if oldest_id != self._oldest_id:
            self._oldest_id = oldest_id
            self._oldest_seen_at = now
            self._stall_reported_at = None
            return
        if oldest_id is None or now - self._oldest_seen_at < LEAD_STALL_SECONDS:
            return
        if (
            self._stall_reported_at is not None
            and now - self._stall_reported_at < STALL_REPORT_SECONDS
        ):
            return
        async with get_transaction(self.queue.sessions, None) as tx:
            pid: int | None = await tx.scalar(get_leader_pid(WorkerTask.INDEXER))
        # the lead was released meanwhile, so the next poll takes it
        if pid is None:
            return
        seconds: float
        _, seconds = await self.queue.get_lag()
        self._stall_reported_at = now
        logger.error(LOG_LEADER_STALLED.format(pid=pid, seconds=seconds))

    async def _beat_while[T](self, work: Coroutine[object, object, T]) -> T:
        """Awaits ``work`` and beats every ``BEAT_SECONDS`` meanwhile."""
        task: asyncio.Task[T] = asyncio.create_task(work)
        try:
            while not task.done():
                self.beat()
                await asyncio.wait({task}, timeout=BEAT_SECONDS)
        except BaseException:
            task.cancel()
            # lets the cancelled work roll back before the error goes on
            await asyncio.gather(task, return_exceptions=True)
            raise
        return task.result()

    async def _migrate_vectors(self) -> None:
        async with get_transaction(self.queue.sessions, None) as tx:
            await self._check_lead(tx)
            old_model: str | None = await self.vectors.get_stored_model(tx)
            old_dimensions: int = await self.vectors.get_dimensions(tx)
            if old_dimensions == self.dimensions and old_model in (
                None,
                self.model_name,
            ):
                return
            await self.vectors.delete_all_vectors(tx)
            if old_dimensions != self.dimensions:
                await self.vectors.set_dimensions(self.dimensions, tx)
            await self.queue.clear_errors(tx)
            count: int = await self.queue.enqueue_all_records(tx)
        logger.warning(
            LOG_INDEX_REBUILT.format(
                old_model=old_model,
                model=self.model_name,
                old_dimensions=old_dimensions,
                dimensions=self.dimensions,
                count=count,
            )
        )

    async def _prune_after_lead_check(self) -> tuple[int, int]:
        """Returns the counts of pruned hypernodes and vectors.

        Raises:
            LeadLostError: this worker no longer leads. Nothing is pruned.
        """
        # lead check and prune in one transaction, so a former leader cannot prune what a new leader is writing
        async with get_transaction(self.queue.sessions, None) as tx:
            await self._check_lead(tx)
            return (
                await self.graph.prune_nodes(tx),
                await self.vectors.prune_vectors(tx),
            )

    async def _check_lead(self, tx: Tx) -> None:
        """Lets the facts be written only by the indexer whose backend still holds the lead.

        Raises:
            LeadLostError: this indexer's leader backend no longer holds the lead.
        """
        if self.leader_pid is None or self._leader_started is None:
            raise LeadLostError(ERROR_LEAD_LOST)
        # a new leader takes over only after this transaction, so a former leader cannot interleave with it
        touched: str | None = await tx.scalar(
            get_lead_touch(WorkerTask.INDEXER, self.leader_pid, self._leader_started)
        )
        if touched is None:
            raise LeadLostError(ERROR_LEAD_LOST)

    async def _log_lag(self) -> None:
        count: int
        seconds: float
        count, seconds = await self.queue.get_lag()
        if count:
            logger.info(LOG_INDEX_LAG.format(count=count, seconds=seconds))


async def run_indexer(
    engine: AsyncEngine, indexer: Indexer, stopping: threading.Event
) -> None:
    """Runs rounds of ``indexer`` while this worker leads, until ``stopping`` is set.

    The lead names the backend of a connection of its own, so it ends with that connection. Without the
    lead the loop retries each poll and reports a leader that leaves records waiting. Prune runs when due and
    no queue row waits for its first try.
    """
    try:
        while not stopping.is_set():
            indexer.beat()
            seconds: float = await _run_indexer_step(engine, indexer)
            if seconds:
                await pause_worker(stopping, seconds)
    finally:
        await indexer.drop_lead()


async def _run_indexer_step(engine: AsyncEngine, indexer: Indexer) -> float:
    """Runs one round if this worker leads and returns the pause before the next step."""
    try:
        if indexer.is_leading and not await indexer.has_lead():
            raise LeadLostError(ERROR_LEAD_LOST)
        if not indexer.is_leading and not await indexer.take_lead(engine):
            await indexer.report_stalled_leader()
            return indexer.settings.poll_seconds
        if await indexer.run_round():
            return 0
        await indexer.run_upkeep()
    except LeadLostError:
        logger.warning(LOG_LEAD_LOST)
        await indexer.drop_lead()
    except Exception:
        logger.exception(LOG_ROUND_FAILED.format(seconds=indexer.settings.poll_seconds))
    return indexer.settings.poll_seconds


async def _discard_connection(connection: AsyncConnection) -> None:
    # a pooled connection would keep the lead, so the connection is discarded
    try:
        await connection.invalidate()
    finally:
        await connection.close()


def _get_record_entries(
    entries: Sequence[QueueEntry], record_id: str
) -> list[QueueEntry]:
    return [entry for entry in entries if entry.record_id == record_id]


def _describe_error(error: Exception) -> str:
    """Returns the first line of the error message, or the error type without one."""
    lines: list[str] = str(error).strip().splitlines()
    return lines[0] if lines else type(error).__name__
