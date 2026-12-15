from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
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
from services import Tx
from services.index_queue import IndexQueue, QueueEntry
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

    async def claim_entries(
        self, limit: int, retry_parked_before: datetime
    ) -> list[QueueEntry]:
        """Returns all rows of the oldest ``limit`` records that are due.

        A record is due when it has an unparked row or a row parked before ``retry_parked_before``.
        Its parked rows come along, so a retry runs together with a new save.
        """
        due: ColumnElement[bool] = self.table.c[IndexQueueColumn.PARKED_AT].is_(
            None
        ) | (self.table.c[IndexQueueColumn.PARKED_AT] < retry_parked_before)
        oldest_ids: Select[str] = (
            select(self.table.c[CommonColumn.RECORD_ID])
            .where(due)
            .group_by(self.table.c[CommonColumn.RECORD_ID])
            .order_by(func.min(self.table.c[CommonColumn.ID]))
            .limit(limit)
        )
        async with get_transaction(self.sessions, None) as tx:
            rows: Sequence[Row] = (
                await tx.execute(
                    select(
                        self.table.c[CommonColumn.ID],
                        self.table.c[CommonColumn.RECORD_ID],
                        self.table.c[IndexQueueColumn.ATTEMPTS],
                        self.table.c[IndexQueueColumn.PARKED_AT].is_not(None),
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

    async def record_failure(self, entry_ids: Sequence[int], error: str) -> int:
        """Counts a failed attempt on the rows, keeps ``error`` and returns the highest attempts count."""
        async with get_transaction(self.sessions, None) as tx:
            attempts: Sequence[int] = (
                await tx.scalars(
                    update(self.table)
                    .where(
                        Conditions.match_any(self.table.c[CommonColumn.ID], entry_ids)
                    )
                    .values(
                        {
                            IndexQueueColumn.ATTEMPTS: self.table.c[
                                IndexQueueColumn.ATTEMPTS
                            ]
                            + 1,
                            IndexQueueColumn.LAST_ERROR: error,
                        }
                    )
                    .returning(self.table.c[IndexQueueColumn.ATTEMPTS])
                )
            ).all()
        return max(attempts, default=0)

    async def park_entries(self, entry_ids: Sequence[int], error: str) -> None:
        """Marks the rows as parked now and keeps ``error``."""
        async with get_transaction(self.sessions, None) as tx:
            await tx.execute(
                update(self.table)
                .where(Conditions.match_any(self.table.c[CommonColumn.ID], entry_ids))
                .values(
                    {
                        IndexQueueColumn.PARKED_AT: func.now(),
                        IndexQueueColumn.LAST_ERROR: error,
                    }
                )
            )

    async def get_parked_record_ids(self) -> list[str]:
        """Returns the distinct ids of records with a parked row, sorted."""
        async with get_transaction(self.sessions, None) as tx:
            return list(
                await tx.scalars(
                    select(self.table.c[CommonColumn.RECORD_ID])
                    .where(self.table.c[IndexQueueColumn.PARKED_AT].is_not(None))
                    .distinct()
                    .order_by(self.table.c[CommonColumn.RECORD_ID])
                )
            )

    async def has_pending(self) -> bool:
        """Whether an unparked row exists."""
        async with get_transaction(self.sessions, None) as tx:
            return bool(
                await tx.scalar(
                    select(
                        exists().where(
                            self.table.c[IndexQueueColumn.PARKED_AT].is_(None)
                        )
                    )
                )
            )

    async def get_oldest_pending_id(self) -> int | None:
        """Returns the id of the oldest unparked row, ``None`` without one."""
        async with get_transaction(self.sessions, None) as tx:
            return await tx.scalar(
                select(func.min(self.table.c[CommonColumn.ID])).where(
                    self.table.c[IndexQueueColumn.PARKED_AT].is_(None)
                )
            )

    async def get_lag(self) -> tuple[int, float]:
        """Returns the count of records with an unparked row and the age in seconds of the oldest such row."""
        unparked: ColumnElement[bool] = self.table.c[IndexQueueColumn.PARKED_AT].is_(
            None
        )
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
                    ).where(unparked)
                )
            ).one()
        return int(row[0]), float(row[1])
