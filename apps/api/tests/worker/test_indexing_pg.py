"""The indexer on a scratch Postgres."""

import asyncio
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pytest
from fakes import FixedEmbeddingService, WaitingEmbeddingService, load_ontology
from helpers import (
    create_database_error,
    get_fact_record_ids,
    get_fact_text,
    needs_database,
    open_fresh_tables,
    run_async,
)
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from config.settings import IndexerSettings
from db import HypernodeModel, IndexQueueModel, VectorModel, WorkerTask
from db.session import create_read_committed_sessionmaker, create_sessionmaker
from services import ConflictError, EmbeddingError
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.ograg.service import OgRagService
from services.postgres.index_queue import PgIndexQueue
from services.postgres.owners import get_leader_pid
from services.postgres.record_store import PgRecordStore
from services.postgres.transaction import FOREIGN_KEY_VIOLATION
from services.postgres.vector_store import PgVectorStore
from worker.indexing.errors import LeadLostError
from worker.indexing.indexer import Indexer, run_indexer

pytestmark = needs_database

POLL_SECONDS: float = 0.2
SETTINGS: IndexerSettings = IndexerSettings(poll_seconds=POLL_SECONDS)
# bounds a wait for something that takes a few polls
FINISH_SECONDS: float = 5.0
# stands in for LOAD_BEAT_SECONDS, so a test sees several beats
BEAT_SECONDS: float = 0.05
# three polls plus the time of one round
LEAD_AGAIN_SECONDS: float = 3 * POLL_SECONDS + 2.0
MACHINE_ID: str = "RC-01"
GROUP_ID: str = "AG-1"
ITEM_ID: str = "KI-9"
SECOND_ITEM_ID: str = "KI-10"
NEW_GROUP_NAME: str = "Output tray"
BROKEN: str = "BROKEN"
ERROR_BROKEN: str = "cannot embed a BROKEN text"
ERROR_MODEL_DOWN: str = "the embedding model is down"
ERROR_CONNECTION: str = "connection refused"
ERROR_MISSING_LINK: str = (
    "conflict (foreign_key_violation): a fact links a missing record"
)
MACHINE: dict[str, Any] = {
    "@type": "Machine",
    "identifier": MACHINE_ID,
    "name": "Robot cell",
}
GROUP: dict[str, Any] = {
    "@type": "AssemblyGroup",
    "identifier": GROUP_ID,
    "name": "Input tray",
    "definedIn": MACHINE_ID,
}
# indexers that create_bench made take the lead, dropped by open_tables_dropping_leads
LEADING_INDEXERS: list[Indexer] = []


def make_item(statement: str) -> dict[str, Any]:
    return {
        "@type": "KnowledgeItem",
        "statement": statement,
        "appliesTo": [GROUP_ID],
    }


GOOD_ITEM: dict[str, Any] = make_item("Chamfer the nest.")
BROKEN_ITEM: dict[str, Any] = make_item(f"{BROKEN} statement.")


class BrokenTextEmbeddingService(FixedEmbeddingService):
    """Fails for every batch with a text containing ``BROKEN``."""

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        if any(BROKEN in item for item in texts):
            raise RuntimeError(ERROR_BROKEN)
        return await super().embed_texts(texts)


class SwitchableEmbeddingService(FixedEmbeddingService):
    """Fails while ``down`` is set."""

    def __init__(self) -> None:
        self.down: bool = True

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        if self.down:
            raise RuntimeError(ERROR_MODEL_DOWN)
        return await super().embed_texts(texts)


class UnreachableEmbeddingService(FixedEmbeddingService):
    """Like an embedding service that is down while ``down`` is set: counts the requests."""

    def __init__(self) -> None:
        self.down: bool = True
        self.requests: int = 0

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        self.requests += 1
        if self.down:
            raise EmbeddingError(ERROR_MODEL_DOWN)
        return await super().embed_texts(texts)


class CountingIndexer(Indexer):
    """Remembers the calls of ``start`` and ``run_round`` in order."""

    calls: list[str]

    async def start_leading(self) -> None:
        self.calls.append("start")
        await super().start_leading()

    async def run_round(self) -> int:
        self.calls.append("round")
        return await super().run_round()


@dataclass
class Bench:
    sessions: async_sessionmaker[AsyncSession]
    service: OgRagService
    queue: PgIndexQueue
    index: PgKnowledgeIndex
    indexer: Indexer


@dataclass
class Leader:
    """A ``run_indexer`` task with its own stop event."""

    task: asyncio.Task[None]
    indexer: CountingIndexer
    stopping: threading.Event = field(default_factory=threading.Event)


@asynccontextmanager
async def open_tables_dropping_leads() -> AsyncGenerator[AsyncEngine]:
    async with open_fresh_tables() as engine:
        try:
            yield engine
        finally:
            # a lead is held by a checked out connection, which dispose doesn't close
            for indexer in LEADING_INDEXERS:
                await indexer.drop_lead()
            LEADING_INDEXERS.clear()


async def create_bench(
    engine: AsyncEngine,
    embeddings: FixedEmbeddingService | None = None,
    clock: Callable[[], float] = time.monotonic,
    indexer_class: type[Indexer] = Indexer,
    lead: bool = True,
) -> Bench:
    """A bench whose indexer takes the lead if ``lead`` is set. The indexer reads committed data, as in the worker."""
    sessions: async_sessionmaker[AsyncSession] = create_read_committed_sessionmaker(
        engine
    )
    write_sessions: async_sessionmaker[AsyncSession] = create_sessionmaker(engine)
    ontology: Ontology = load_ontology()
    records = PgRecordStore(
        sessions, identity_property_names=ontology.get_identity_property_names()
    )
    queue = PgIndexQueue(sessions)
    graph = PgGraphStore(sessions)
    vectors = PgVectorStore(sessions)
    index = PgKnowledgeIndex(
        sessions,
        ontology,
        records,
        graph,
        vectors,
        embeddings or FixedEmbeddingService(),
        queue,
    )
    indexer: Indexer = indexer_class(
        queue, lambda: index, records, graph, vectors, SETTINGS, clock=clock
    )
    if isinstance(indexer, CountingIndexer):
        indexer.calls = []
    if lead:
        assert await indexer.take_lead(engine)
        LEADING_INDEXERS.append(indexer)
    service = OgRagService(
        ontology,
        PgRecordStore(
            write_sessions,
            identity_property_names=ontology.get_identity_property_names(),
        ),
        PgIndexQueue(write_sessions),
    )
    return Bench(sessions, service, queue, index, indexer)


async def save_tree(bench: Bench, item: dict[str, Any]) -> None:
    await bench.service.upsert_records(
        {MACHINE_ID: MACHINE, GROUP_ID: GROUP, ITEM_ID: item}
    )


async def requeue(bench: Bench, record_ids: Sequence[str]) -> None:
    """Replaces the queue by one row per id."""
    async with bench.sessions() as session, session.begin():
        await session.execute(delete(IndexQueueModel))
        await bench.queue.enqueue_records(record_ids, session)


async def get_rows(bench: Bench) -> list[IndexQueueModel]:
    async with bench.sessions() as session:
        return list(
            await session.scalars(select(IndexQueueModel).order_by(IndexQueueModel.id))
        )


async def park_broken_item(bench: Bench) -> None:
    await save_tree(bench, BROKEN_ITEM)
    await requeue(bench, [ITEM_ID])
    for _ in range(SETTINGS.max_attempts):
        await bench.indexer.run_round()


async def wait_until(condition: Callable[[], Coroutine[object, object, bool]]) -> None:
    async def poll() -> None:
        while not await condition():
            await asyncio.sleep(POLL_SECONDS / 4)

    await asyncio.wait_for(poll(), FINISH_SECONDS)


async def get_leader_pids(engine: AsyncEngine) -> list[int]:
    async with engine.connect() as conn:
        return list(await conn.scalars(get_leader_pid(WorkerTask.INDEXER)))


def start_leader(engine: AsyncEngine, bench: Bench) -> Leader:
    assert isinstance(bench.indexer, CountingIndexer)
    stopping = threading.Event()
    task: asyncio.Task[None] = asyncio.create_task(
        run_indexer(engine, bench.indexer, stopping)
    )
    return Leader(task, bench.indexer, stopping)


async def stop_leaders(*leaders: Leader) -> None:
    for leader in leaders:
        leader.stopping.set()
    await asyncio.gather(*(leader.task for leader in leaders))


async def terminate_leader(engine: AsyncEngine, pid: int | None) -> None:
    """Ends the leader backend and waits until it is gone."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})

    async def has_no_leader() -> bool:
        return not await get_leader_pids(engine)

    await wait_until(has_no_leader)


def test_a_round_indexes_queued_records_and_removes_their_rows():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)

            assert await bench.indexer.run_round() == 3
            assert await get_fact_record_ids(bench.sessions) == {
                MACHINE_ID,
                GROUP_ID,
                ITEM_ID,
            }
            assert await get_rows(bench) == []
            assert await bench.index.is_index_complete()

    run_async(check)


def test_a_change_during_a_round_is_indexed_by_the_next_round():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = WaitingEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, GOOD_ITEM)
            first_round: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), FINISH_SECONDS)
                await bench.service.upsert_record(
                    GROUP_ID, {**GROUP, "name": NEW_GROUP_NAME}
                )
            finally:
                embeddings.released.set()
                await first_round

            assert NEW_GROUP_NAME not in await get_fact_text(bench.sessions, ITEM_ID)
            await bench.indexer.run_round()
            assert f"AssemblyGroup name: {NEW_GROUP_NAME}" in await get_fact_text(
                bench.sessions, ITEM_ID
            )

    run_async(check)


class SwitchableBrokenTextEmbeddingService(SwitchableEmbeddingService):
    """Fails while ``down`` is set, and for every batch with a text containing ``BROKEN``."""

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        if any(BROKEN in item for item in texts):
            raise RuntimeError(ERROR_BROKEN)
        return await super().embed_texts(texts)


def test_a_bad_record_is_isolated_and_the_others_are_indexed():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await save_tree(bench, BROKEN_ITEM)
            await requeue(bench, [MACHINE_ID, ITEM_ID])

            assert await bench.indexer.run_round() == 1
            assert await get_fact_record_ids(bench.sessions) == {MACHINE_ID, GROUP_ID}
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [(row.record_id, row.attempts) for row in rows] == [(ITEM_ID, 1)]
            assert rows[0].last_error == ERROR_BROKEN

    run_async(check)


def test_a_record_failing_three_times_is_parked():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await park_broken_item(bench)

            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [row.parked_at is not None for row in rows] == [True]
            assert await bench.index.is_index_complete()

    run_async(check)


def test_a_parked_record_saved_again_becomes_searchable():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await park_broken_item(bench)
            await bench.service.upsert_record(ITEM_ID, GOOD_ITEM)
            await bench.indexer.run_round()

            assert ITEM_ID in await get_fact_record_ids(bench.sessions)
            assert await get_rows(bench) == []

    run_async(check)


def test_records_failing_while_the_model_is_down_count_no_attempts():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, SwitchableEmbeddingService())
            await save_tree(bench, GOOD_ITEM)
            for _ in range(SETTINGS.max_attempts):
                assert await bench.indexer.run_round() == 0

            rows: list[IndexQueueModel] = await get_rows(bench)
            assert len(rows) == 3
            assert all(row.parked_at is None and row.attempts == 0 for row in rows)
            assert not await bench.index.is_index_complete()

    run_async(check)


def test_records_that_fail_while_the_model_works_are_parked():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await save_tree(bench, BROKEN_ITEM)
            await bench.service.upsert_records(
                {SECOND_ITEM_ID: make_item(f"Another {BROKEN} statement.")}
            )
            await requeue(bench, [ITEM_ID, SECOND_ITEM_ID])
            for _ in range(SETTINGS.max_attempts):
                assert await bench.indexer.run_round() == 0

            rows: list[IndexQueueModel] = await get_rows(bench)
            assert {row.record_id for row in rows} == {ITEM_ID, SECOND_ITEM_ID}
            assert all(row.parked_at is not None for row in rows)
            assert bench.indexer.outage_since is None
            assert await bench.index.is_index_complete()

    run_async(check)


def test_a_passed_check_ends_an_outage_although_no_record_is_indexed():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = SwitchableBrokenTextEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, BROKEN_ITEM)
            await requeue(bench, [ITEM_ID])
            assert await bench.indexer.run_round() == 0
            assert bench.indexer.outage_since is not None
            embeddings.down = False
            assert await bench.indexer.run_round() == 0

            assert bench.indexer.outage_since is None
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [row.attempts for row in rows] == [1]

    run_async(check)


def test_an_unreachable_embedding_service_is_an_outage_without_attempts():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings: UnreachableEmbeddingService = UnreachableEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, GOOD_ITEM)
            assert await bench.indexer.run_round() == 0

            assert embeddings.requests == 1
            assert bench.indexer.outage_since is not None
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert all(row.attempts == 0 for row in rows)
            embeddings.down = False
            assert await bench.indexer.run_round() == len(rows)
            assert bench.indexer.outage_since is None
            assert await get_rows(bench) == []

    run_async(check)


def test_a_database_error_while_claiming_is_an_outage(monkeypatch: pytest.MonkeyPatch):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)

            async def refuse_claim(*_: object) -> None:
                raise ConnectionRefusedError(ERROR_CONNECTION)

            with monkeypatch.context() as patch:
                patch.setattr(bench.queue, "claim_entries", refuse_claim)
                assert await bench.indexer.run_round() == 0

            assert bench.indexer.outage_since is not None
            assert await bench.indexer.run_round() == 3
            assert bench.indexer.outage_since is None

    run_async(check)


def test_a_round_that_fails_after_writing_facts_keeps_its_rows(
    monkeypatch: pytest.MonkeyPatch,
):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)

            async def fail_remove(entry_ids: Sequence[int]) -> None:
                raise ConnectionResetError(ERROR_CONNECTION)

            with monkeypatch.context() as patch:
                patch.setattr(bench.queue, "remove_entries", fail_remove)
                with pytest.raises(ConnectionResetError):
                    await bench.indexer.run_round()

            assert len(await get_rows(bench)) == 3
            assert await get_fact_record_ids(bench.sessions) == {
                MACHINE_ID,
                GROUP_ID,
                ITEM_ID,
            }
            assert await bench.indexer.run_round() == 3
            assert await get_rows(bench) == []

    run_async(check)


def test_only_one_indexer_leads():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            leaders: list[Leader] = [
                start_leader(
                    engine,
                    await create_bench(
                        engine, indexer_class=CountingIndexer, lead=False
                    ),
                )
                for _ in range(2)
            ]
            try:

                async def has_a_leader() -> bool:
                    return any("start" in leader.indexer.calls for leader in leaders)

                await wait_until(has_a_leader)
                await asyncio.sleep(3 * POLL_SECONDS)
                starts: list[int] = [
                    leader.indexer.calls.count("start") for leader in leaders
                ]
                assert sorted(starts) == [0, 1]

                first: Leader = leaders[starts.index(1)]
                second: Leader = leaders[starts.index(0)]
                await stop_leaders(first)

                async def second_leads() -> bool:
                    return "start" in second.indexer.calls

                await wait_until(second_leads)
            finally:
                await stop_leaders(*leaders)

    run_async(check)


def test_a_worker_without_the_lead_does_not_wait_while_the_leader_writes():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            follower: Bench = await create_bench(engine, lead=False)
            async with bench.sessions() as session, session.begin():
                await bench.indexer._ensure_lead(session)
                assert not await asyncio.wait_for(
                    follower.indexer.take_lead(engine), FINISH_SECONDS
                )

    run_async(check)


def test_a_takeover_waits_for_the_write_of_the_former_leader():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            successor: Bench = await create_bench(engine, lead=False)
            async with bench.sessions() as session, session.begin():
                await bench.indexer._ensure_lead(session)
                await terminate_leader(engine, bench.indexer.leader_pid)
                takeover: asyncio.Task[bool] = asyncio.create_task(
                    successor.indexer.take_lead(engine)
                )
                await asyncio.sleep(3 * POLL_SECONDS)
                assert not takeover.done()
            assert await asyncio.wait_for(takeover, FINISH_SECONDS)
            LEADING_INDEXERS.append(successor.indexer)

    run_async(check)


def test_the_indexer_takes_the_lead_again_after_its_connection_drops():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(
                engine, indexer_class=CountingIndexer, lead=False
            )
            leader: Leader = start_leader(engine, bench)
            try:

                async def has_one_leader() -> bool:
                    return len(await get_leader_pids(engine)) == 1

                await wait_until(has_one_leader)
                first_pids: list[int] = await get_leader_pids(engine)
                async with engine.connect() as conn:
                    await conn.execute(
                        text("SELECT pg_terminate_backend(:pid)"),
                        {"pid": first_pids[0]},
                    )
                await save_tree(bench, GOOD_ITEM)

                async def leads_and_indexed_again() -> bool:
                    pids: list[int] = await get_leader_pids(engine)
                    return (
                        len(pids) == 1
                        and pids != first_pids
                        and await bench.index.is_index_complete()
                    )

                await asyncio.wait_for(
                    wait_until(leads_and_indexed_again), LEAD_AGAIN_SECONDS
                )
                assert not leader.task.done()
            finally:
                await stop_leaders(leader)

    run_async(check)


def test_a_round_that_lost_the_lead_while_embedding_writes_nothing():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = WaitingEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, GOOD_ITEM)
            first_round: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), FINISH_SECONDS)
                await terminate_leader(engine, bench.indexer.leader_pid)
            finally:
                embeddings.released.set()
            with pytest.raises(LeadLostError):
                await first_round

            assert await get_fact_record_ids(bench.sessions) == set()
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert len(rows) == 3
            assert all(row.attempts == 0 for row in rows)

    run_async(check)


def test_an_embedding_model_that_cannot_load_is_an_outage():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)
            loads: list[int] = []

            def load_after_one_failure() -> PgKnowledgeIndex:
                loads.append(len(loads))
                if len(loads) == 1:
                    raise OSError(ERROR_MODEL_DOWN)
                return bench.index

            bench.indexer.create_index = load_after_one_failure
            assert await bench.indexer.run_round() == 0
            assert bench.indexer.outage_since is not None
            assert await bench.indexer.run_round() == 3
            assert bench.indexer.outage_since is None

    run_async(check)


async def count_index_rows(bench: Bench) -> tuple[int, int]:
    """Returns the counts of hypernodes and vectors."""
    async with bench.sessions() as session:
        nodes: int = (
            await session.scalar(select(func.count()).select_from(HypernodeModel)) or 0
        )
        vectors: int = (
            await session.scalar(select(func.count()).select_from(VectorModel)) or 0
        )
    return nodes, vectors


def test_a_record_deleted_during_a_round_repeats_the_round():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = WaitingEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            embeddings.released.set()
            await save_tree(bench, GOOD_ITEM)
            assert await bench.indexer.run_round() == 3
            embeddings.started.clear()
            embeddings.released.clear()
            await save_tree(bench, make_item("Deburr the nest."))

            round_task: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), FINISH_SECONDS)
                await bench.service.delete_record(ITEM_ID)
            finally:
                embeddings.released.set()
            assert await round_task == 0

            assert bench.indexer.outage_since is None
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert {row.record_id for row in rows} == {MACHINE_ID, GROUP_ID, ITEM_ID}
            assert all(row.attempts == 0 and row.parked_at is None for row in rows)

            assert await bench.indexer.run_round() == 3
            assert await get_rows(bench) == []
            assert await get_fact_record_ids(bench.sessions) == {MACHINE_ID, GROUP_ID}

    run_async(check)


def test_a_prune_by_an_indexer_that_lost_the_lead_removes_nothing():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)
            await bench.indexer.run_round()
            # leaves the hypernode of the old statement and its vector unused
            await save_tree(bench, make_item("Deburr the nest."))
            await bench.indexer.run_round()
            before: tuple[int, int] = await count_index_rows(bench)

            await terminate_leader(engine, bench.indexer.leader_pid)
            with pytest.raises(LeadLostError):
                await bench.indexer.prune_index()
            assert await count_index_rows(bench) == before

            new_leader: Bench = await create_bench(engine)
            await new_leader.indexer.prune_index()
            after: tuple[int, int] = await count_index_rows(bench)
            assert after[0] < before[0] and after[1] < before[1]

    run_async(check)


def test_a_change_that_keeps_coming_back_parks_its_record(
    monkeypatch: pytest.MonkeyPatch,
):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)
            index_records: Callable[
                [Sequence[str], Callable[[AsyncSession], Awaitable[None]] | None],
                Coroutine[object, object, None],
            ] = bench.index.index_records

            async def fail_for_the_item(
                record_ids: Sequence[str],
                fence: Callable[[AsyncSession], Coroutine[object, object, None]]
                | None = None,
            ) -> None:
                if ITEM_ID in record_ids:
                    error = ConflictError(ERROR_MISSING_LINK)
                    error.__cause__ = create_database_error(FOREIGN_KEY_VIOLATION)
                    raise error
                await index_records(record_ids, fence)

            with monkeypatch.context() as patch:
                patch.setattr(bench.index, "index_records", fail_for_the_item)
                for _ in range(SETTINGS.max_attempts):
                    assert await bench.indexer.run_round() == 0
                assert all(row.attempts == 0 for row in await get_rows(bench))
                for _ in range(SETTINGS.max_attempts):
                    await bench.indexer.run_round()

            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [(row.record_id, row.parked_at is not None) for row in rows] == [
                (ITEM_ID, True)
            ]

    run_async(check)


def test_a_slow_round_beats_the_heartbeat(monkeypatch: pytest.MonkeyPatch):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = WaitingEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            beats: list[float] = []
            bench.indexer.beat = lambda: beats.append(time.monotonic())
            monkeypatch.setattr(
                "worker.indexing.indexer.LOAD_BEAT_SECONDS", BEAT_SECONDS
            )
            await save_tree(bench, GOOD_ITEM)
            round_task: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), FINISH_SECONDS)
                beats_before: int = len(beats)

                async def beats_twice() -> bool:
                    return len(beats) - beats_before >= 2

                await wait_until(beats_twice)
            finally:
                embeddings.released.set()

            assert await round_task == 3

    run_async(check)


def test_an_embedding_model_that_loads_slowly_is_an_outage_until_it_loads(
    monkeypatch: pytest.MonkeyPatch,
):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            now: list[float] = [0.0]
            bench: Bench = await create_bench(engine, clock=lambda: now[0])
            await save_tree(bench, GOOD_ITEM)
            loading = threading.Event()
            loaded = threading.Event()

            def load_slowly() -> PgKnowledgeIndex:
                loading.set()
                loaded.wait(FINISH_SECONDS)
                return bench.index

            async def has_started() -> bool:
                return loading.is_set()

            async def is_reported() -> bool:
                return bench.indexer.outage_since is not None

            bench.indexer.create_index = load_slowly
            monkeypatch.setattr(
                "worker.indexing.indexer.LOAD_BEAT_SECONDS", BEAT_SECONDS
            )
            round_task: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await wait_until(has_started)
                now[0] = 61.0
                await wait_until(is_reported)
            finally:
                loaded.set()
            assert await round_task == 3
            assert bench.indexer.outage_since is None

    run_async(check)
