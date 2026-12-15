class RecordsFailedError(Exception):
    """Indexing failed with an error that is not one of the ``OUTAGE_ERRORS``, so it may be the records' fault."""


class RecordsChangedError(Exception):
    """A record of the round changed while the round ran. Neither an outage nor the records' fault."""

    def __init__(self, condition: str) -> None:
        super().__init__(condition)
        self.condition: str = condition


class IndexUnavailableError(Exception):
    """The knowledge index cannot be created, or the database or the embedding model fails."""


class LeadLostError(Exception):
    """This worker no longer holds the indexer lead, so it must not write facts."""
