from __future__ import annotations

from abc import abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from services.database import Tx


@dataclass(frozen=True)
class QueueEntry:
    """Row of the index queue.

    Attributes:
        id: queue row id, grows with every enqueue.
        record_id: id of the record to index.
        last_error: error of the last failed try, ``None`` before a failure.
    """

    id: int
    record_id: str
    last_error: str | None


class IndexQueue(Protocol):
    """Queue of record ids that wait for the indexer. Record writes enqueue, one indexer claims and removes."""

    @abstractmethod
    async def enqueue_records(self, record_ids: Sequence[str], tx: Tx) -> None:
        """Adds one row per id, duplicates included, in the transaction of the record write."""
        ...

    @abstractmethod
    async def enqueue_all_records(self, tx: Tx) -> int:
        """Adds one row per stored record and returns their count."""
        ...
