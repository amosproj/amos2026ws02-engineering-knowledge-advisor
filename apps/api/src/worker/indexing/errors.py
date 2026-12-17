class LeadLostError(Exception):
    """This worker no longer holds the indexer lead, so it must not write facts."""
