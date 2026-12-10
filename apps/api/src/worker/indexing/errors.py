class RecordsFailedError(Exception):
    """Indexing failed with an error that is not one of the ``OUTAGE_ERRORS``, so it may be the records' fault."""


class IndexUnavailableError(Exception):
    """The knowledge index, with its embedding model, cannot be created."""


class LeadLostError(Exception):
    """This worker no longer holds the indexer lead, so it must not write facts."""
