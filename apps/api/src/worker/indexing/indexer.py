from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Collection, Coroutine, Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import Row, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from config.settings import IndexerSettings
from db.names import WorkerTask
from logger import logger
from services import ConflictError, EmbeddingError, GraphStore, Record, Tx
from services.graph.knowledge_index import PgKnowledgeIndex
from services.index_queue import QueueEntry
from services.postgres.index_queue import PgIndexQueue
from services.postgres.owners import get_lead_takeover, get_lead_touch, get_leader_pid
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import (
    DEADLOCK_DETECTED,
    FOREIGN_KEY_VIOLATION,
    get_condition,
    get_transaction,
)
from services.postgres.vector_store import PgVectorStore
from worker import pause_worker
from worker.indexing.errors import (
    IndexUnavailableError,
    LeadLostError,
    RecordsChangedError,
    RecordsFailedError,
)

OUTAGE_PAUSE_SECONDS: float = 10
OUTAGE_REPORT_SECONDS: float = 60
# below the worker's heartbeat stale time
LOAD_BEAT_SECONDS: float = 10
MODEL_LOAD_REPORT_SECONDS: float = 60
LEAD_STALL_SECONDS: float = 300
DELETED_CLASS: str = "deleted"
# embedded when records fail, to tell a broken record from a broken model
CHECK_TEXT: str = "search index check"
UNKNOWN_WAITING: str = "An unknown number of"

# a record changed while the round ran: the next round reads it again
CHANGED_SQLSTATES: tuple[str, ...] = (FOREIGN_KEY_VIOLATION, DEADLOCK_DETECTED)
# the database, the embedding service or the machine failed, not a record
OUTAGE_ERRORS: tuple[type[Exception], ...] = (
    SQLAlchemyError,
    ConflictError,
    EmbeddingError,
    OSError,
)

ERROR_LEAD_LOST: str = "this worker no longer leads the indexer"
ERROR_MODEL_STILL_LOADING: str = "still loading after {seconds:.0f} s"
ERROR_DATABASE_CHECK: str = "the database check failed: {error}"
ERROR_MODEL_CHECK: str = "the embedding model check failed: {error}"

LOG_RECORD_PARKED: str = (
    "Record {record_id} ({cls}) is missing from the search index: indexing failed {attempts} times: {error}."
    " It is retried on its next save or within an hour."
)
LOG_PARKED_RECORDS: str = (
    "{count} records are missing from the search index: {record_ids}"
)
LOG_RECORD_SEARCHABLE_AGAIN: str = "Record {record_id} is searchable again"
LOG_ROUND_REPEATED: str = (
    "Index round repeated: records changed while it ran ({condition})"
)
LOG_RECORD_FAILED: str = "Indexing record {record_id} failed ({attempts} of {max_attempts} attempts): {error}"
LOG_INDEXING_OUTAGE: str = (
    "Search index is not being updated: indexing failed for {count} records of a round: {error}."
    " {waiting} records are waiting. Retrying in {seconds:.0f} s."
)
LOG_INDEX_DATABASE_FAILED: str = (
    "Search index is not being updated: the database failed: {error}."
    " {waiting} records are waiting. Retrying in {seconds:.0f} s."
)
LOG_EMBEDDING_MODEL_UNAVAILABLE: str = (
    "Search index is not being updated: the embedding model cannot be loaded: {error}."
    " {waiting} records are waiting. Retrying in {seconds:.0f} s."
)
LOG_EMBEDDING_MODEL_LOADING: str = (
    "Search index is not being updated: the embedding model is still loading after {seconds:.0f} s."
    " {waiting} records are waiting."
)
LOG_INDEXING_STILL_DOWN: str = (
    "Search index is still not being updated after {seconds:.0f} s: {error}."
    " {waiting} records are waiting."
)
LOG_INDEXING_RECOVERED: str = (
    "Search index is being updated again after {seconds:.0f} s"
)
LOG_INDEX_LAG: str = (
    "Index queue: {count} records waiting, oldest since {seconds:.0f} s"
)
LOG_PRUNED: str = "Pruned {nodes} unused hypernodes and {vectors} unused vectors"
LOG_LEAD_TAKEN: str = "This worker runs the indexer"
LOG_LEAD_LOST: str = "This worker lost the indexer lead, it tries to take it again"
LOG_LEADER_STALLED: str = (
    "Search index is not being updated: worker {pid} holds the indexer lead"
    " but the oldest record has waited {seconds:.0f} s"
)


class Indexer:
    """Rebuilds the facts of queued records and removes exactly the rows it indexed.

    Attributes:
        outage_since: clock time when the current outage began, ``None`` while indexing works.
        leader_pid: database backend that holds the lead for this indexer, ``None`` without the lead.
    """

    def __init__(
        self,
        queue: PgIndexQueue,
        create_index: Callable[[], PgKnowledgeIndex],
        records: PgRecordStore,
        graph: GraphStore,
        vectors: PgVectorStore,
        settings: IndexerSettings,
        clock: Callable[[], float] = time.monotonic,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """
        Args:
            queue: queue of the records to index.
            create_index: creates the index that builds and stores the facts. Called on the first round.
            records: where the class of a parked record is read, and whether it still exists.
            graph: pruned of unused hypernodes.
            vectors: pruned of unused vectors.
            settings: batch size, attempts and intervals.
            clock: seconds for the outage logs and the upkeep times.
            beat: tells the worker's heartbeat that the indexer is alive.
        """
        self.queue: PgIndexQueue = queue
        self.create_index: Callable[[], PgKnowledgeIndex] = create_index
        self.records: PgRecordStore = records
        self.graph: GraphStore = graph
        self.vectors: PgVectorStore = vectors
        self.settings: IndexerSettings = settings
        self.clock: Callable[[], float] = clock
        self.beat: Callable[[], None] = beat
        self.outage_since: float | None = None
        self.leader_pid: int | None = None
        self._leader_started: datetime | None = None
        self._knowledge_index: PgKnowledgeIndex | None = None
        self._leader: AsyncConnection | None = None
        self._outage_reported_at: float = 0.0
        self._stall_reported_at: float | None = None
        # the oldest unparked row a follower saw, and when it first saw it as oldest
        self._oldest_id: int | None = None
        self._oldest_seen_at: float = 0.0
        self._next_prune: float = 0.0
        self._next_report: float = 0.0
        # rounds in a row whose records changed while they ran
        self._repeats: int = 0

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
        except OUTAGE_ERRORS:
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
        """Runs once after this worker takes the lead, before the first round.

        Empty for now. Re-embedding after an embedding model change goes here: compare the configured model with
        the model of the stored vectors and enqueue all records on a change.
        """

    async def run_round(self) -> int:
        """Indexes the records of the oldest queue rows, removes these rows and returns the count of records indexed.

        If the batch fails, each record is indexed alone. When records fail alone, the database and the embedding
        model are checked: if a check fails, or the database or the model fails during the round, the round is an
        outage and no attempt is counted. Otherwise each failing record counts a failed attempt and is parked after
        ``max_attempts``. A round whose records changed while it ran keeps its rows for the next round, without
        counting an attempt, up to ``max_attempts`` rounds in a row. After that a change counts as a failure of its
        record.

        Raises:
            LeadLostError: the lead was lost before the facts were written. The rows stay.
        """
        try:
            index: PgKnowledgeIndex = await self._get_index()
        except IndexUnavailableError as error:
            await self.report_outage(LOG_EMBEDDING_MODEL_UNAVAILABLE, error)
            return 0
        retry_parked_before: datetime = datetime.now(UTC) - timedelta(
            seconds=self.settings.retry_parked_seconds
        )
        try:
            entries: list[QueueEntry] = await self.queue.claim_entries(
                self.settings.batch_size, retry_parked_before
            )
        except OUTAGE_ERRORS as error:
            await self.report_outage(LOG_INDEX_DATABASE_FAILED, error)
            return 0
        record_ids = list(dict.fromkeys(entry.record_id for entry in entries))
        if not record_ids:
            self._repeats = 0
            self.report_recovery()
            return 0

        try:
            await self._index_records(index, record_ids)
        except RecordsChangedError as error:
            if self._repeat_round(error):
                return 0
            return await self._index_one_by_one(index, entries, record_ids)
        except OUTAGE_ERRORS as error:
            await self.report_outage(LOG_INDEXING_OUTAGE, error, len(record_ids))
            return 0
        except RecordsFailedError:
            return await self._index_one_by_one(index, entries, record_ids)
        self._repeats = 0
        await self._remove_queue_rows(entries, record_ids)
        self.report_recovery()
        await self._log_lag()
        return len(record_ids)

    async def run_upkeep(self) -> None:
        """Prunes and reports the parked records when each is due and the queue is empty."""
        now: float = self.clock()
        prune_due: bool = now >= self._next_prune
        report_due: bool = now >= self._next_report
        if not (prune_due or report_due) or await self.queue.has_pending():
            return
        if prune_due:
            await self.prune_index()
            self._next_prune = now + self.settings.prune_interval_seconds
        if report_due:
            await self.report_parked()
            self._next_report = now + self.settings.report_parked_seconds

    async def prune_index(self) -> None:
        """Deletes hypernodes no fact uses, then vectors no hypernode uses, behind the same fence as the facts.

        Raises:
            LeadLostError: this worker no longer leads. Nothing is pruned.
        """
        nodes: int
        vectors: int
        nodes, vectors = await self._beat_while(self._prune_behind_fence())
        if nodes or vectors:
            logger.info(LOG_PRUNED.format(nodes=nodes, vectors=vectors))

    async def report_parked(self) -> None:
        """Logs the parked records, if any."""
        record_ids: list[str] = await self.queue.get_parked_record_ids()
        if record_ids:
            logger.error(
                LOG_PARKED_RECORDS.format(
                    count=len(record_ids), record_ids=", ".join(record_ids)
                )
            )

    async def report_outage(
        self,
        start_log: str,
        error: Exception,
        count: int = 0,
        seconds: float | None = None,
    ) -> None:
        """Logs ``start_log`` when an outage begins, then ``LOG_INDEXING_STILL_DOWN`` at most every minute.

        Args:
            start_log: one of the outage start logs, formatted with ``count``, ``error``, ``waiting`` and ``seconds``.
            error: why indexing stopped.
            count: records of the failed round.
            seconds: ``seconds`` of ``start_log``, ``None`` for the pause before the next round.
        """
        now: float = self.clock()
        expected: bool = isinstance(error, EmbeddingError)
        level: int = logging.WARNING if expected else logging.ERROR
        if self.outage_since is None:
            self.outage_since = self._outage_reported_at = now
            logger.log(
                level,
                start_log.format(
                    count=count,
                    error=_describe_error(error),
                    waiting=await self._describe_waiting(),
                    seconds=OUTAGE_PAUSE_SECONDS if seconds is None else seconds,
                ),
                exc_info=None if expected else error,
            )
        elif now - self._outage_reported_at >= OUTAGE_REPORT_SECONDS:
            self._outage_reported_at = now
            logger.log(
                level,
                LOG_INDEXING_STILL_DOWN.format(
                    seconds=now - self.outage_since,
                    error=_describe_error(error),
                    waiting=await self._describe_waiting(),
                ),
            )

    async def report_stalled_leader(self) -> None:
        """Logs ``LOG_LEADER_STALLED`` when the same unparked row stayed the oldest for ``LEAD_STALL_SECONDS``.

        Called by a worker without the lead. Logs once, then at most every ``OUTAGE_REPORT_SECONDS``.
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
            and now - self._stall_reported_at < OUTAGE_REPORT_SECONDS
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

    def report_repeat(self, condition: str) -> None:
        """Logs that a round is repeated because its records changed while it ran."""
        logger.info(LOG_ROUND_REPEATED.format(condition=condition))

    def report_recovery(self) -> None:
        """Logs the end of the current outage, if any."""
        if self.outage_since is not None:
            logger.info(
                LOG_INDEXING_RECOVERED.format(seconds=self.clock() - self.outage_since)
            )
            self.forget_outage()

    def forget_outage(self) -> None:
        """Ends the current outage without a log, for a worker without the lead: only the leader can tell whether indexing works again."""
        self.outage_since = None

    async def _get_index(self) -> PgKnowledgeIndex:
        """
        Raises:
            IndexUnavailableError: the index cannot be created, e.g. the embedding model cannot be loaded.
        """
        if self._knowledge_index is None:
            started: float = self.clock()

            async def report_slow_load() -> None:
                seconds: float = self.clock() - started
                if seconds >= MODEL_LOAD_REPORT_SECONDS:
                    await self.report_outage(
                        LOG_EMBEDDING_MODEL_LOADING,
                        IndexUnavailableError(
                            ERROR_MODEL_STILL_LOADING.format(seconds=seconds)
                        ),
                        seconds=seconds,
                    )

            try:
                self._knowledge_index = await self._beat_while(
                    asyncio.to_thread(self.create_index), report_slow_load
                )
            except Exception as error:
                raise IndexUnavailableError(_describe_error(error)) from error
        return self._knowledge_index

    async def _beat_while[T](
        self,
        work: Coroutine[object, object, T],
        on_beat: Callable[[], Coroutine[object, object, None]] | None = None,
    ) -> T:
        """Awaits ``work`` and beats every ``LOAD_BEAT_SECONDS`` meanwhile, each time with ``on_beat`` if given."""
        task: asyncio.Task[T] = asyncio.create_task(work)
        try:
            while not task.done():
                self.beat()
                if on_beat is not None:
                    await on_beat()
                await asyncio.wait({task}, timeout=LOAD_BEAT_SECONDS)
        except BaseException:
            task.cancel()
            # lets the cancelled work roll back before the error goes on
            await asyncio.gather(task, return_exceptions=True)
            raise
        return task.result()

    async def _prune_behind_fence(self) -> tuple[int, int]:
        """Returns the counts of pruned hypernodes and vectors.

        Raises:
            LeadLostError: this worker no longer leads. Nothing is pruned.
        """
        # one transaction behind the fence, so a former leader cannot prune what a new leader is writing
        async with get_transaction(self.queue.sessions, None) as tx:
            await self._ensure_lead(tx)
            return (
                await self.graph.prune_nodes(tx),
                await self.vectors.prune_vectors(tx),
            )

    async def _index_one_by_one(
        self,
        index: PgKnowledgeIndex,
        entries: Sequence[QueueEntry],
        record_ids: Sequence[str],
    ) -> int:
        failures: list[tuple[str, RecordsFailedError]] = []
        indexed: int = 0
        changed: bool = False
        for record_id in record_ids:
            self.beat()
            try:
                await self._index_records(index, [record_id])
            except RecordsChangedError as error:
                changed = True
                if self._repeat_round(error):
                    break
                failures.append((record_id, _get_record_failure(error)))
                continue
            except OUTAGE_ERRORS as error:
                await self.report_outage(LOG_INDEXING_OUTAGE, error, len(record_ids))
                return indexed
            except RecordsFailedError as error:
                failures.append((record_id, error))
                continue
            await self._remove_queue_rows(entries, [record_id])
            indexed += 1

        if failures:
            try:
                await self._check_health(index)
            except IndexUnavailableError as error:
                await self.report_outage(LOG_INDEXING_OUTAGE, error, len(failures))
                return indexed
            self.report_recovery()
        for record_id, error in failures:
            await self._count_failure(entries, record_id, error)
        if indexed and not changed:
            self._repeats = 0
        if indexed:
            self.report_recovery()
        await self._log_lag()
        return indexed

    async def _check_health(self, index: PgKnowledgeIndex) -> None:
        """
        Raises:
            IndexUnavailableError: the database or the embedding model fails.
        """
        try:
            async with get_transaction(self.queue.sessions, None) as tx:
                await tx.execute(select(1))
        except OUTAGE_ERRORS as error:
            raise IndexUnavailableError(
                ERROR_DATABASE_CHECK.format(error=_describe_error(error))
            ) from error
        try:
            await index.embeddings.embed_texts([CHECK_TEXT])
        except Exception as error:
            raise IndexUnavailableError(
                ERROR_MODEL_CHECK.format(error=_describe_error(error))
            ) from error

    def _repeat_round(self, error: RecordsChangedError) -> bool:
        """Reports a repeat and returns ``True``, or ``False`` once ``max_attempts`` rounds in a row were repeated."""
        if self._repeats >= self.settings.max_attempts:
            return False
        self._repeats += 1
        self.report_repeat(error.condition)
        return True

    async def _index_records(
        self, index: PgKnowledgeIndex, record_ids: Sequence[str]
    ) -> None:
        """
        Raises:
            RecordsChangedError: a record changed while it was indexed.
            RecordsFailedError: indexing failed with an error that is not one of the ``OUTAGE_ERRORS``.
            LeadLostError: the lead was lost before the facts were written.
        """
        try:
            await self._beat_while(
                index.index_records(record_ids, fence=self._ensure_lead)
            )
        except LeadLostError:
            raise
        except Exception as error:
            condition: str | None = get_condition(error, CHANGED_SQLSTATES)
            if condition is not None:
                raise RecordsChangedError(condition) from error
            if isinstance(error, OUTAGE_ERRORS):
                raise
            raise RecordsFailedError(_describe_error(error)) from error

    async def _ensure_lead(self, tx: Tx) -> None:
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

    async def _remove_queue_rows(
        self, entries: Sequence[QueueEntry], record_ids: Collection[str]
    ) -> None:
        await self.queue.remove_entries(_get_entry_ids(entries, record_ids))
        for record_id in dict.fromkeys(
            entry.record_id
            for entry in entries
            if entry.parked and entry.record_id in record_ids
        ):
            # a parked record deleted meanwhile left the index instead
            if await self.records.get_record(record_id) is not None:
                logger.info(LOG_RECORD_SEARCHABLE_AGAIN.format(record_id=record_id))

    async def _count_failure(
        self, entries: Sequence[QueueEntry], record_id: str, error: Exception
    ) -> None:
        entry_ids: list[int] = _get_entry_ids(entries, {record_id})
        message: str = _describe_error(error)
        attempts: int = await self.queue.record_failure(entry_ids, message)
        if attempts < self.settings.max_attempts:
            logger.warning(
                LOG_RECORD_FAILED.format(
                    record_id=record_id,
                    attempts=attempts,
                    max_attempts=self.settings.max_attempts,
                    error=message,
                ),
                exc_info=error,
            )
            return
        await self.queue.park_entries(entry_ids, message)
        record: Record | None = await self.records.get_record(record_id)
        logger.error(
            LOG_RECORD_PARKED.format(
                record_id=record_id,
                cls=DELETED_CLASS if record is None else record.cls,
                attempts=attempts,
                error=message,
            ),
            exc_info=error,
        )

    async def _describe_waiting(self) -> str:
        try:
            count: int
            count, _ = await self.queue.get_lag()
        except OUTAGE_ERRORS:
            return UNKNOWN_WAITING
        return str(count)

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
    lead the loop retries each poll and reports a leader that leaves records waiting. Prune and the report of
    parked records run when due and the queue is empty.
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
            indexer.forget_outage()
            await indexer.report_stalled_leader()
            return indexer.settings.poll_seconds
        indexed: int = await indexer.run_round()
        if indexer.outage_since is not None:
            return OUTAGE_PAUSE_SECONDS
        if indexed:
            return 0
        await indexer.run_upkeep()
    except LeadLostError:
        logger.warning(LOG_LEAD_LOST)
        await indexer.drop_lead()
        indexer.forget_outage()
    except OUTAGE_ERRORS as error:
        await indexer.report_outage(LOG_INDEX_DATABASE_FAILED, error)
        return OUTAGE_PAUSE_SECONDS
    return indexer.settings.poll_seconds


async def _discard_connection(connection: AsyncConnection) -> None:
    # a pooled connection would keep the lead, so the connection is discarded
    try:
        await connection.invalidate()
    finally:
        await connection.close()


def _get_entry_ids(
    entries: Sequence[QueueEntry], record_ids: Collection[str]
) -> list[int]:
    return [entry.id for entry in entries if entry.record_id in record_ids]


def _get_record_failure(error: RecordsChangedError) -> RecordsFailedError:
    """A change that keeps coming back, as a failure of its record with the first line of the error behind it."""
    cause: BaseException | None = error.__cause__
    return RecordsFailedError(
        _describe_error(cause) if isinstance(cause, Exception) else error.condition
    )


def _describe_error(error: Exception) -> str:
    """Returns the first line of the error message, or the error type without one."""
    lines: list[str] = str(error).strip().splitlines()
    return lines[0] if lines else type(error).__name__
