from enum import StrEnum

# markup the frontend turns into citations, machine cards and part links
FACT_CITE_TAG: str = "fact-cite"
MACHINE_CARD_BLOCK: str = "machine-card"
PART_LINK_SCHEME: str = "part"


class ToolName(StrEnum):
    """Names of the chat tools."""

    RETRIEVE_FACTS = "retrieve_facts"
    GET_RECORD = "get_record"
    GET_KNOWLEDGE = "get_knowledge"
    GET_MACHINES = "get_machines"


class ToolArgument(StrEnum):
    """Argument names of the chat tools."""

    QUERY = "query"
    RECORD_ID = "record_id"
    RECORD_IDS = "record_ids"
    OFFSET = "offset"
