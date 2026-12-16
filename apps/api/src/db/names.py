from enum import StrEnum


class TableName(StrEnum):
    RECORDS = "records"
    LINKS = "record_links"
    UPLOADS = "uploads"
    VECTORS = "ograg_vectors"
    HYPERNODES = "ograg_hypernodes"
    FACTS = "ograg_facts"
    FACT_NODES = "ograg_fact_nodes"
    INDEX_QUEUE = "ograg_index_queue"
    WORKER_LEADS = "worker_leads"


class CommonColumn(StrEnum):
    ID = "id"
    RECORD_ID = "record_id"
    NODE_ID = "node_id"
    ANCHOR_ID = "anchor_id"
    LANE = "lane"
    VALUE = "value"
    POSITION = "position"


class SystemColumn(StrEnum):
    """Postgres system columns."""

    XMIN = "xmin"  # id of the transaction that wrote the row


class RecordColumn(StrEnum):
    CLS = "cls"
    GRAPH = "graph"
    INPUT = "input"
    ONTOLOGY_VERSION = "ontology_version"
    REVIEW = "review"
    UPDATED_AT = "updated_at"
    IDENTITY_VALUES = "identity_values"


class LinkColumn(StrEnum):
    PROPERTY_NAME = "property_name"
    TARGET_ID = "target_id"


class VectorColumn(StrEnum):
    KIND = "kind"
    MODEL = "model"
    EMBEDDING = "embedding"


class HypernodeColumn(StrEnum):
    KEY = "key"
    KEY_VID = "key_vid"
    VALUE_VID = "value_vid"
    LEXICAL = "lexical"


class FactColumn(StrEnum):
    SORT_KEY = "sort_key"
    TEXT = "text"


class FactNodeColumn(StrEnum):
    FACT_ID = "fact_id"


class IndexQueueColumn(StrEnum):
    ENQUEUED_AT = "enqueued_at"
    ATTEMPTS = "attempts"
    LAST_ERROR = "last_error"
    PARKED_AT = "parked_at"


class ActivityColumn(StrEnum):
    """Columns of PostgreSQL's ``pg_stat_activity`` view, one row per backend."""

    PID = "pid"
    BACKEND_START = "backend_start"


class WorkerColumn(StrEnum):
    """The backend of the worker connection that owns a row."""

    WORKER_PID = "worker_pid"
    WORKER_STARTED_AT = "worker_started_at"


class WorkerLeadColumn(StrEnum):
    TASK = "task"


class WorkerTask(StrEnum):
    """Tasks that one worker at a time runs."""

    INDEXER = "indexer"


class UploadColumn(StrEnum):
    FILE_ID = "file_id"
    STATUS = "status"
    ERROR_CODE = "error_code"
    SOURCE_KEY = "source_key"
    PREVIEW_KEY = "preview_key"
    MODEL_KEY = "model_key"
    SIZE_BYTES = "size_bytes"
    SHA256 = "sha256"
    UP_AXIS = "up_axis"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    QUEUED_AT = "queued_at"


class UploadStatus(StrEnum):
    UPLOADING = "uploading"
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class UpAxis(StrEnum):
    X = "X"
    Y = "Y"
    Z = "Z"
    MINUS_X = "-X"
    MINUS_Y = "-Y"
    MINUS_Z = "-Z"


QUEUED_INDEX: str = f"ix_{TableName.UPLOADS}_{UploadStatus.QUEUED}"
STATUS_CHECK: str = f"ck_{TableName.UPLOADS}_{UploadColumn.STATUS}"
QUEUE_TIME_CHECK: str = f"ck_{TableName.UPLOADS}_queue_time"
UP_AXIS_CHECK: str = f"ck_{TableName.UPLOADS}_{UploadColumn.UP_AXIS}"
