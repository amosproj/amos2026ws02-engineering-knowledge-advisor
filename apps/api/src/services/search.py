from __future__ import annotations

from abc import abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from config.settings import SearchSettings
from services.database import Tx
from services.hypergraph import FactView


class SearchMode(StrEnum):
    """How a property's values are searched (``og:search``). Members are plain strings."""

    SEMANTIC = "semantic"
    """By meaning (embeddings). Default for text."""
    LEXICAL = "lexical"
    """By spelling (``pg_trgm``). For identifiers and codes."""
    FILTER = "filter"
    """As a number for filters. Default for numbers."""


class Confidence(StrEnum):
    """How closely a retrieved fact matches the query. Members are plain strings."""

    CONFIDENT = "confident"
    """A matched value passes the confident similarity."""
    PARTIAL = "partial"
    """Matched values pass only the search thresholds."""


@dataclass
class Retrieval:
    """Knowledge retrieval result.

    Attributes:
        facts: retrieved context in set-cover order.
        best_similarity: best semantic similarity to the query of any hypernode.
        best_lexical: best spelling similarity to the query of a ``lexical`` value.
        confidence: each fact's confidence by fact id.
    """

    facts: list[FactView]
    best_similarity: float
    best_lexical: float = 0.0
    confidence: dict[int, Confidence] = field(default_factory=dict[int, Confidence])


class KnowledgeIndex(Protocol):
    """Writes and reads the knowledge hypergraph. Call to keep in sync with stored records."""

    @abstractmethod
    async def index_records(
        self,
        record_ids: Sequence[str],
        check_lead: Callable[[Tx], Awaitable[None]] | None = None,
    ) -> None:
        """Rebuilds the facts of ``record_ids`` from their committed state and queues records that copy a changed identity.

        Reads, then builds and embeds outside a transaction, then writes in one short transaction. Ids without a
        record count as deleted: their facts are dropped.

        Args:
            record_ids: records whose facts may have changed, duplicates allowed.
            check_lead: called first in the write transaction. Raising there cancels the write.

        Raises:
            ConflictError: detected concurrent write.
        """
        ...

    @abstractmethod
    async def is_index_complete(self) -> bool:
        """Whether no record waits for indexing. Records the indexer gave up on are ignored."""
        ...

    @abstractmethod
    async def retrieve_facts(self, query: str, settings: SearchSettings) -> Retrieval:
        """Returns the facts for ``query``. Hypernodes by meaning and spelling, then a greedy set cover.

        Args:
            query: search request.
            settings: search query settings.
        """
        ...
