from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import override

from sqlalchemy import (
    CTE,
    ColumnElement,
    Row,
    Select,
    Table,
    distinct,
    exists,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import IndexQueueModel, RecordModel
from db.names import CommonColumn, IndexQueueColumn
from services import IndexQueue, QueueEntry, Tx
from services.postgres.shared import Conditions
from services.postgres.transaction import get_batches, get_transaction


class PgIndexQueue(IndexQueue):
    """Postgres-based ``IndexQueue``. The indexer-side methods open their own transaction and take no row locks."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        """
        Args:
            sessions: opens a session for each indexer-side call.
        """
        self.sessions: async_sessionmaker[AsyncSession] = sessions
        self.table: Table = IndexQueueModel.get_table()

    @override
    async def enqueue_records(self, record_ids: Sequence[str], tx: Tx) -> None:
        for batch in get_batches(record_ids):
            await tx.execute(
                insert(self.table), [{CommonColumn.RECORD_ID: id} for id in batch]
            )

    async def ensure_queued(self, record_ids: Sequence[str], tx: Tx) -> None:
        """Adds one row per id without a row, in the write of the indexer that checked its lead.

        Any row is enough, also a failed one: its next try reads the current records.
        """
        for batch in get_batches(record_ids):
            queued_ids: set[str] = set(
                await tx.scalars(
                    select(self.table.c[CommonColumn.RECORD_ID]).where(
                        Conditions.match_any(
                            self.table.c[CommonColumn.RECORD_ID], batch
                        )
                    )
                )
            )
            await self.enqueue_records(
                [record_id for record_id in batch if record_id not in queued_ids], tx
            )

    @override
    async def enqueue_all_records(self, tx: Tx) -> int:
        inserted: CTE = (
            insert(self.table)
            .from_select(
                [CommonColumn.RECORD_ID],
                select(RecordModel.id).order_by(RecordModel.id),
            )
            .returning(self.table.c[CommonColumn.ID])
            .cte("inserted")
        )
        return (
            await tx.execute(select(func.count()).select_from(inserted))
        ).scalar_one()

    async def claim_entries(self, limit: int) -> list[QueueEntry]:
        """Returns all rows of ``limit`` records, the oldest first.

        Records whose rows all failed come after the others, so failing records cannot hold back new saves.
        They wait until ``retry_after`` has passed and take turns by it.
        """
        retry_after: ColumnElement[datetime] = self.table.c[
            IndexQueueColumn.RETRY_AFTER
        ]
        is_due: ColumnElement[bool] = ~_has_failed(self.table) | (
            retry_after <= func.now()
        )
        oldest_ids: Select[str] = (
            select(self.table.c[CommonColumn.RECORD_ID])
            .group_by(self.table.c[CommonColumn.RECORD_ID])
            .having(func.bool_or(is_due))
            .order_by(
                func.bool_and(_has_failed(self.table)),
                func.min(retry_after).nulls_first(),
                func.min(self.table.c[CommonColumn.ID]),
            )
            .limit(limit)
        )
        async with get_transaction(self.sessions, None) as tx:
            rows: Sequence[Row] = (
                await tx.execute(
                    select(
                        self.table.c[CommonColumn.ID],
                        self.table.c[CommonColumn.RECORD_ID],
                        self.table.c[IndexQueueColumn.LAST_ERROR],
                    )
                    .where(self.table.c[CommonColumn.RECORD_ID].in_(oldest_ids))
                    .order_by(self.table.c[CommonColumn.ID])
                )
            ).all()
        return [QueueEntry(*row) for row in rows]

    async def remove_entries(self, entry_ids: Sequence[int]) -> None:
        """Deletes the rows with exactly these ids."""
        async with get_transaction(self.sessions, None) as tx:
            await tx.execute(
                self.table.delete().where(
                    Conditions.match_any(self.table.c[CommonColumn.ID], entry_ids)
                )
            )

    async def record_error(
        self, entry_ids: Sequence[int], error: str, retry_seconds: float
    ) -> None:
        """Keeps ``error`` on the rows, which are claimed again after ``retry_seconds``."""
        async with get_transaction(self.sessions, None) as tx:
            await tx.execute(
                update(self.table)
                .where(Conditions.match_any(self.table.c[CommonColumn.ID], entry_ids))
                .values(
                    {
                        IndexQueueColumn.LAST_ERROR: error,
                        IndexQueueColumn.RETRY_AFTER: func.now()
                        + timedelta(seconds=retry_seconds),
                    }
                )
            )

    async def clear_errors(self, tx: Tx) -> None:
        """Clears the error of every row, so its record is tried like a new save."""
        await tx.execute(
            update(self.table)
            .where(_has_failed(self.table))
            .values({IndexQueueColumn.LAST_ERROR: None})
        )

    async def has_pending(self) -> bool:
        """Whether a row waits for its first try."""
        async with get_transaction(self.sessions, None) as tx:
            return bool(
                await tx.scalar(select(exists().where(~_has_failed(self.table))))
            )

    async def get_oldest_pending_id(self) -> int | None:
        """Returns the id of the oldest row that waits for its first try, ``None`` without one."""
        async with get_transaction(self.sessions, None) as tx:
            return await tx.scalar(
                select(func.min(self.table.c[CommonColumn.ID])).where(
                    ~_has_failed(self.table)
                )
            )

    async def get_lag(self) -> tuple[int, float]:
        """Returns the count of queued records and the age in seconds of the oldest row."""
        async with get_transaction(self.sessions, None) as tx:
            row: Row = (
                await tx.execute(
                    select(
                        func.count(distinct(self.table.c[CommonColumn.RECORD_ID])),
                        func.coalesce(
                            func.extract(
                                "epoch",
                                func.now()
                                - func.min(self.table.c[IndexQueueColumn.ENQUEUED_AT]),
                            ),
                            0,
                        ),
                    )
                )
            ).one()
        return int(row[0]), float(row[1])


def _has_failed(table: Table) -> ColumnElement[bool]:
    return table.c[IndexQueueColumn.LAST_ERROR].is_not(None)
