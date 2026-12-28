"""The indexer on a scratch Postgres."""

import asyncio
import threading
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pytest
from fakes import (
    EMBEDDING_MODEL_NAME,
    FixedEmbeddingService,
    WaitingEmbeddingService,
    load_ontology,
)
from helpers import (
    get_fact_record_ids,
    get_fact_text,
    needs_database,
    open_fresh_tables,
    run_async,
)
from sqlalchemy import Row, delete, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from config.embedding import EMBEDDING_DIMENSIONS
from config.settings import IndexerSettings
from db import FactModel, HypernodeModel, IndexQueueModel, VectorModel, WorkerTask
from db.session import create_read_committed_sessionmaker, create_sessionmaker
from services.graph.graph_store import PgGraphStore
from services.graph.knowledge_index import PgKnowledgeIndex
from services.ograg.ontology import Ontology
from services.ograg.service import OgRagService
from services.postgres.index_queue import PgIndexQueue
from services.postgres.owners import get_leader_pid
from services.postgres.record_store import PgRecordStore
from services.postgres.vector_store import PgVectorStore
from worker.indexing.errors import LeadLostError
from worker.indexing.indexer import Indexer, run_indexer

pytestmark = needs_database

POLL_SECONDS: float = 0.2
SETTINGS: IndexerSettings = IndexerSettings(poll_seconds=POLL_SECONDS, retry_seconds=0)
# bounds a wait for something that takes a few polls
FINISH_SECONDS: float = 5.0
# stands in for the indexer's BEAT_SECONDS, so a test sees several beats
BEAT_SECONDS: float = 0.05
# three polls plus the time of one round
LEAD_AGAIN_SECONDS: float = 3 * POLL_SECONDS + 2.0
FAILING_ROUNDS: int = 4
MACHINE_ID: str = "RC-01"
GROUP_ID: str = "AG-1"
ITEM_ID: str = "KI-9"
SECOND_ITEM_ID: str = "KI-10"
OTHER_MODEL_NAME: str = "test:other-embeddings"
DIMENSIONS: int = EMBEDDING_DIMENSIONS
INSTANCE_ID: str = "AI-1"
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
OTHER_MACHINE_ID: str = "RC-02"
OTHER_MACHINE: dict[str, Any] = {
    "@type": "Machine",
    "identifier": OTHER_MACHINE_ID,
    "name": "Packing line",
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
INSTANCE: dict[str, Any] = {
    "@type": "AssemblyInstance",
    "name": "Tray left",
    "instanceOf": GROUP_ID,
    "rootOf": MACHINE_ID,
}


def make_instance_item(statement: str) -> dict[str, Any]:
    return {**make_item(statement), "appliesTo": [], "appliesToInstance": [INSTANCE_ID]}


class BrokenTextEmbeddingService(FixedEmbeddingService):
    """Fails for every batch with a text containing ``BROKEN`` until ``fixed`` is set."""

    def __init__(self) -> None:
        self.fixed: bool = False

    async def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not self.fixed and any(BROKEN in item for item in texts):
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
    model_name: str = EMBEDDING_MODEL_NAME,
    dimensions: int = DIMENSIONS,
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
        queue, index, graph, vectors, SETTINGS, model_name, dimensions, clock=clock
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


async def save_instance_tree(bench: Bench, item: dict[str, Any]) -> None:
    """Saves a machine, a group, an instance of the group and ``item`` on the instance, and indexes them."""
    await bench.service.upsert_records(
        {MACHINE_ID: MACHINE, GROUP_ID: GROUP, INSTANCE_ID: INSTANCE, ITEM_ID: item}
    )
    await run_rounds(bench)


async def run_rounds(bench: Bench) -> list[int]:
    """Runs rounds until one indexes nothing and returns the counts of the rounds before."""
    counts: list[int] = []
    count: int = await bench.indexer.run_round()
    while count:
        counts.append(count)
        count = await bench.indexer.run_round()
    return counts


async def get_fact_ids(bench: Bench, record_ids: Sequence[str]) -> dict[str, int]:
    """The fact id of each record. A rebuilt fact gets a new id."""
    async with bench.sessions() as session:
        rows: Sequence[Row[str, int]] = (
            await session.execute(
                select(FactModel.record_id, FactModel.id).where(
                    FactModel.record_id.in_(record_ids)
                )
            )
        ).all()
    return {record_id: fact_id for record_id, fact_id in rows}


async def get_queued_ids(bench: Bench) -> list[str]:
    return [row.record_id for row in await get_rows(bench)]


async def get_rows(bench: Bench) -> list[IndexQueueModel]:
    async with bench.sessions() as session:
        return list(
            await session.scalars(select(IndexQueueModel).order_by(IndexQueueModel.id))
        )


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
            await requeue(bench, [ITEM_ID])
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
            await run_rounds(bench)
            assert f"AssemblyGroup name: {NEW_GROUP_NAME}" in await get_fact_text(
                bench.sessions, ITEM_ID
            )

    run_async(check)


def test_a_bad_record_is_isolated_and_the_others_are_indexed():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await save_tree(bench, BROKEN_ITEM)
            await requeue(bench, [ITEM_ID, MACHINE_ID])

            assert await bench.indexer.run_round() == 1
            assert await get_fact_record_ids(bench.sessions) == {MACHINE_ID}
            assert await bench.indexer.run_round() == 1
            assert await get_fact_record_ids(bench.sessions) == {MACHINE_ID, GROUP_ID}
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [(row.record_id, row.last_error) for row in rows] == [
                (ITEM_ID, ERROR_BROKEN)
            ]

    run_async(check)


def test_a_bad_record_is_tried_again_each_round_and_indexed_once_fixed():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = BrokenTextEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, BROKEN_ITEM)
            await requeue(bench, [ITEM_ID])
            for _ in range(FAILING_ROUNDS):
                assert await bench.indexer.run_round() == 0
            assert [row.record_id for row in await get_rows(bench)] == [ITEM_ID]

            embeddings.fixed = True
            assert await bench.indexer.run_round() == 1
            assert ITEM_ID in await get_fact_record_ids(bench.sessions)
            assert await get_rows(bench) == []

    run_async(check)


def test_renaming_a_group_queues_its_instances_and_the_items_on_them():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_instance_tree(bench, make_instance_item("Chamfer the nest."))
            await bench.service.upsert_record(
                GROUP_ID, {**GROUP, "name": NEW_GROUP_NAME}
            )

            assert await bench.indexer.run_round() == 1
            assert await get_queued_ids(bench) == [INSTANCE_ID, ITEM_ID]
            assert await run_rounds(bench) == [2]
            assert NEW_GROUP_NAME in await get_fact_text(bench.sessions, INSTANCE_ID)
            assert NEW_GROUP_NAME in await get_fact_text(bench.sessions, ITEM_ID)

    run_async(check)


def test_a_change_of_a_field_that_is_not_copied_queues_nothing():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_instance_tree(bench, make_instance_item("Chamfer the nest."))
            kept_ids: dict[str, int] = await get_fact_ids(bench, [INSTANCE_ID, ITEM_ID])
            await bench.service.upsert_record(
                GROUP_ID, {**GROUP, "description": "Feeds the press."}
            )

            assert await bench.indexer.run_round() == 1
            assert await get_rows(bench) == []
            assert await get_fact_ids(bench, [INSTANCE_ID, ITEM_ID]) == kept_ids

    run_async(check)


def test_a_broken_descendant_does_not_stop_a_renamed_group():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await bench.service.upsert_records(
                {
                    MACHINE_ID: MACHINE,
                    GROUP_ID: GROUP,
                    INSTANCE_ID: INSTANCE,
                    ITEM_ID: make_instance_item(f"{BROKEN} statement."),
                }
            )
            for _ in range(FAILING_ROUNDS):
                await bench.indexer.run_round()
            await bench.service.upsert_record(
                GROUP_ID, {**GROUP, "name": NEW_GROUP_NAME}
            )

            assert await bench.indexer.run_round() == 1
            assert NEW_GROUP_NAME in await get_fact_text(bench.sessions, GROUP_ID)
            assert await bench.indexer.run_round() == 1
            assert NEW_GROUP_NAME in await get_fact_text(bench.sessions, INSTANCE_ID)
            assert await get_fact_record_ids(bench.sessions) == {
                MACHINE_ID,
                GROUP_ID,
                INSTANCE_ID,
            }
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert {row.record_id for row in rows} == {ITEM_ID}
            assert rows[-1].last_error == ERROR_BROKEN

    run_async(check)


def test_moving_a_group_replaces_the_machine_name_in_its_items():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)
            await run_rounds(bench)
            assert MACHINE["name"] in await get_fact_text(bench.sessions, ITEM_ID)

            await bench.service.upsert_records(
                {
                    OTHER_MACHINE_ID: OTHER_MACHINE,
                    GROUP_ID: {**GROUP, "definedIn": OTHER_MACHINE_ID},
                }
            )
            await run_rounds(bench)

            item_text: str = await get_fact_text(bench.sessions, ITEM_ID)
            assert MACHINE["name"] not in item_text
            assert OTHER_MACHINE["name"] in item_text
            assert await get_rows(bench) == []

    run_async(check)


def test_a_failed_record_waits_for_its_retry_unless_it_is_saved_again():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = BrokenTextEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            bench.indexer.settings = SETTINGS.model_copy(update={"retry_seconds": 3600})
            await save_tree(bench, BROKEN_ITEM)
            await requeue(bench, [ITEM_ID])
            assert await bench.indexer.run_round() == 0

            embeddings.fixed = True
            assert await bench.indexer.run_round() == 0
            await bench.service.upsert_record(ITEM_ID, BROKEN_ITEM)
            assert await bench.indexer.run_round() == 1
            assert await get_rows(bench) == []

    run_async(check)


def test_a_round_where_every_record_fails_keeps_them_for_the_next_round():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = SwitchableEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            await save_tree(bench, GOOD_ITEM)
            for _ in range(FAILING_ROUNDS):
                assert await bench.indexer.run_round() == 0
            rows: list[IndexQueueModel] = await get_rows(bench)
            assert [row.last_error for row in rows] == [ERROR_MODEL_DOWN] * 3

            embeddings.down = False
            assert await bench.indexer.run_round() == 3
            assert await get_rows(bench) == []

    run_async(check)


def test_a_database_error_while_claiming_fails_the_round(
    monkeypatch: pytest.MonkeyPatch,
):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            bench: Bench = await create_bench(engine)
            await save_tree(bench, GOOD_ITEM)

            async def refuse_claim(*_: object) -> None:
                raise ConnectionRefusedError(ERROR_CONNECTION)

            with monkeypatch.context() as patch:
                patch.setattr(bench.queue, "claim_entries", refuse_claim)
                with pytest.raises(ConnectionRefusedError):
                    await bench.indexer.run_round()

            assert await bench.indexer.run_round() == 3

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
            assert await get_fact_record_ids(bench.sessions) == {MACHINE_ID}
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
                await bench.indexer._check_lead(session)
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
                await bench.indexer._check_lead(session)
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
            assert all(row.last_error is None for row in rows)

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


def test_a_record_deleted_while_indexed_is_indexed_again_next_round():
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
            await requeue(bench, [ITEM_ID])

            round_task: asyncio.Task[int] = asyncio.create_task(
                bench.indexer.run_round()
            )
            try:
                await asyncio.wait_for(embeddings.started.wait(), FINISH_SECONDS)
                await bench.service.delete_record(ITEM_ID)
            finally:
                embeddings.released.set()
            assert await round_task == 0

            rows: list[IndexQueueModel] = await get_rows(bench)
            assert {row.record_id for row in rows} == {ITEM_ID}
            assert all(row.last_error is None for row in rows)

            assert await bench.indexer.run_round() == 1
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


def test_a_slow_round_beats_the_heartbeat(monkeypatch: pytest.MonkeyPatch):
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            embeddings = WaitingEmbeddingService()
            bench: Bench = await create_bench(engine, embeddings)
            beats: list[float] = []
            bench.indexer.beat = lambda: beats.append(time.monotonic())
            monkeypatch.setattr("worker.indexing.indexer.BEAT_SECONDS", BEAT_SECONDS)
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


class OtherModelEmbeddingService(FixedEmbeddingService):
    name: str = OTHER_MODEL_NAME


async def get_vector_models(bench: Bench) -> set[str]:
    async with bench.sessions() as session:
        return set(await session.scalars(select(VectorModel.model)))


async def get_queued_record_ids(bench: Bench) -> set[str]:
    return {row.record_id for row in await get_rows(bench)}


async def get_column_dimensions(bench: Bench) -> int:
    async with bench.sessions() as session:
        return await PgVectorStore(bench.sessions).get_dimensions(session)


async def count_hypernodes_without_vectors(bench: Bench) -> int:
    async with bench.sessions() as session:
        vector_ids = select(VectorModel.id)
        return (
            await session.execute(
                select(func.count())
                .select_from(HypernodeModel)
                .where(
                    HypernodeModel.key_vid.not_in(vector_ids)
                    | HypernodeModel.value_vid.not_in(vector_ids)
                )
            )
        ).scalar_one()


async def create_indexed_bench(engine: AsyncEngine) -> Bench:
    """A bench whose records are indexed with the test model, its lead dropped for the next bench."""
    bench: Bench = await create_bench(engine)
    await save_tree(bench, GOOD_ITEM)
    assert await bench.indexer.run_round() == 3
    await bench.indexer.drop_lead()
    return bench


def test_a_new_embedding_model_rebuilds_the_index_with_its_vectors():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            await create_indexed_bench(engine)
            bench: Bench = await create_bench(
                engine, OtherModelEmbeddingService(), model_name=OTHER_MODEL_NAME
            )

            assert await get_vector_models(bench) == set()
            assert await get_queued_record_ids(bench) == {
                MACHINE_ID,
                GROUP_ID,
                ITEM_ID,
            }
            assert not await bench.index.is_index_complete()
            assert await bench.indexer.run_round() == 3
            assert await get_vector_models(bench) == {OTHER_MODEL_NAME}
            assert await count_hypernodes_without_vectors(bench) == 0
            assert await bench.index.is_index_complete()

    run_async(check)


def test_the_same_embedding_model_keeps_the_vectors_and_queues_nothing():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            await create_indexed_bench(engine)
            bench: Bench = await create_bench(engine)

            assert await get_vector_models(bench) == {EMBEDDING_MODEL_NAME}
            assert await get_rows(bench) == []

    run_async(check)


def test_a_new_vector_size_changes_the_vector_column():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            await create_indexed_bench(engine)
            dimensions: int = DIMENSIONS + 1
            bench: Bench = await create_bench(engine, dimensions=dimensions)

            assert await get_column_dimensions(bench) == dimensions
            assert await get_vector_models(bench) == set()
            assert await get_queued_record_ids(bench) == {
                MACHINE_ID,
                GROUP_ID,
                ITEM_ID,
            }

    run_async(check)


def test_a_new_vector_size_without_vectors_queues_all_records():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            indexed: Bench = await create_indexed_bench(engine)
            async with indexed.sessions() as session, session.begin():
                await session.execute(delete(VectorModel))
            dimensions: int = DIMENSIONS + 1
            bench: Bench = await create_bench(engine, dimensions=dimensions)

            assert await get_column_dimensions(bench) == dimensions
            assert await get_queued_record_ids(bench) == {
                MACHINE_ID,
                GROUP_ID,
                ITEM_ID,
            }

    run_async(check)


def test_a_new_embedding_model_clears_the_errors_and_indexes_failed_records():
    async def check() -> None:
        async with open_tables_dropping_leads() as engine:
            failing: Bench = await create_bench(engine, BrokenTextEmbeddingService())
            await save_tree(failing, BROKEN_ITEM)
            await failing.indexer.run_round()
            assert ITEM_ID in {row.record_id for row in await get_rows(failing)}
            await failing.indexer.drop_lead()
            bench: Bench = await create_bench(
                engine, OtherModelEmbeddingService(), model_name=OTHER_MODEL_NAME
            )

            assert all(row.last_error is None for row in await get_rows(bench))
            assert await bench.indexer.run_round() == 3
            assert ITEM_ID in await get_fact_record_ids(bench.sessions)
            assert await get_rows(bench) == []

    run_async(check)
