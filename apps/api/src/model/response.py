from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, RootModel

from model.request import CamelModel, RecordNode
from services.ograg.ontology import EdgeType
from services.search import SearchMode
from services.uploads import UpAxis, UploadStatus

NO_FILE: Literal["empty"] = "empty"

FileStatus = UploadStatus | Literal["empty"]

FIELD_DESCRIPTION_UPLOAD: str = "Upload of a file record: status, size, error code and times. Null before the first upload."
FIELD_DESCRIPTION_VERSION: str = (
    "Changes on every save. Send as If-Match with PUT, PATCH or DELETE."
)
FIELD_DESCRIPTION_RECORD: str = "Validated record. Links hold target ids."
FIELD_DESCRIPTION_RECORD_ID: str = "Record id."
FIELD_DESCRIPTION_DISPLAY_NAME: str = "Name to show."
FIELD_DESCRIPTION_COMMENT: str = "What it means."


class RecordWritten(CamelModel):
    """Response of ``POST /records``, ``PUT /records/{id}`` and ``PATCH /records/{id}``.

    Attributes:
        warnings: validation drops
        version: record version after the write
    """

    id: str = Field(description=FIELD_DESCRIPTION_RECORD_ID)
    warnings: list[str] = Field(description="Validation drops: what was left out.")
    version: str = Field(description=FIELD_DESCRIPTION_VERSION)


class RecordsDeleted(CamelModel):
    """Response of ``DELETE /records/{id}``.

    Attributes:
        deleted_ids: id of deleted record + ids of deleted orphans
        marked_ids: ids of records that lost their last parent link and were marked for review
    """

    deleted_ids: list[str] = Field(
        description="The record and every record deleted with it."
    )
    marked_ids: list[str] = Field(
        description="Records that lost their last parent link, marked for review."
    )


class RecordToReview(CamelModel):
    """A marked record."""

    id: str = Field(description=FIELD_DESCRIPTION_RECORD_ID)
    review: str = Field(description="Why the record needs a review.")
    record: RecordNode = Field(description=FIELD_DESCRIPTION_RECORD)
    version: str = Field(description=FIELD_DESCRIPTION_VERSION)


class Records(RootModel[list[RecordNode]]):
    """Response of ``GET /records``. Wraps list of validated nodes, sorted by id."""


class FileUpload(CamelModel):
    """Upload state of a file record."""

    id: str = Field(description="File record id.")
    status: UploadStatus = Field(description="Where the file is in its life cycle.")
    queue_position: int | None = Field(
        default=None,
        exclude_if=lambda position: position is None,
        description="1-based position among queued CAD uploads; omitted while not queued.",
    )
    error_code: str | None = Field(description="Why the file failed, else null.")
    size_bytes: int = Field(description="Announced size, checked on complete.")
    created_at: datetime = Field(description="When the upload form was requested.")
    updated_at: datetime = Field(description="Last status change.")
    has_model: bool = Field(
        description="Whether the 3D model (GLB) can be downloaded: GET /records/{id}/model."
    )
    up_axis: UpAxis = Field(
        description="Axis of the CAD file shown upwards in the 3D view."
    )


class RecordNodeWithScore(CamelModel):
    """A record node with a lexical search similarity score."""

    record: RecordNode = Field(description=FIELD_DESCRIPTION_RECORD)
    similarity_score: float = Field(
        description="Lexical similarity score (0.0–1.0, higher is more similar)."
    )


class RecordView(CamelModel):
    """A record with the extras asked for by ``include``."""

    record: RecordNode = Field(description=FIELD_DESCRIPTION_RECORD)
    version: str = Field(description=FIELD_DESCRIPTION_VERSION)
    status: FileStatus | None = Field(
        default=None,
        description="Most urgent upload status of the record's files: uploading, queued, processing, failed, ready.",
    )
    queue_position: int | None = Field(
        default=None,
        exclude_if=lambda position: position is None,
        description="1-based position of the queued CAD upload represented by this status.",
    )
    upload: FileUpload | None = Field(
        default=None, description=FIELD_DESCRIPTION_UPLOAD
    )
    children: list[RecordNode] | None = Field(
        default=None,
        description="Records whose parent links point to the record.",
    )
    similarity_score: float | None = Field(
        default=None,
        description="How similar the record is to the query.",
    )


class RecordTree(CamelModel):
    """Response of ``GET /records/{id}/tree``. Record with every record below it."""

    record: RecordNode = Field(description=FIELD_DESCRIPTION_RECORD)
    version: str = Field(description=FIELD_DESCRIPTION_VERSION)
    status: FileStatus | None = Field(
        default=None,
        description="Most urgent upload status of the record's files: uploading, queued, processing, failed, ready.",
    )
    queue_position: int | None = Field(
        default=None,
        exclude_if=lambda position: position is None,
        description="1-based position of the queued CAD upload represented by this status.",
    )
    upload: FileUpload | None = Field(
        default=None, description=FIELD_DESCRIPTION_UPLOAD
    )
    children: list[RecordTree] = Field(
        description="Records whose parent links point to the record."
    )


class RecordAncestors(CamelModel):
    """Response of ``GET /records/{id}/ancestors``. Record with its parents up to the top."""

    record: RecordNode = Field(description=FIELD_DESCRIPTION_RECORD)
    version: str = Field(description=FIELD_DESCRIPTION_VERSION)
    status: FileStatus | None = Field(
        default=None,
        description="Most urgent upload status of the record's files: uploading, queued, processing, failed, ready.",
    )
    queue_position: int | None = Field(
        default=None,
        exclude_if=lambda position: position is None,
        description="1-based position of the queued CAD upload represented by this status.",
    )
    upload: FileUpload | None = Field(
        default=None, description=FIELD_DESCRIPTION_UPLOAD
    )
    parents: list[RecordAncestors] = Field(
        description="Records whose parent links point to the record."
    )


class UploadForm(CamelModel):
    """Presigned POST form: send ``fields`` and then the file as ``file`` to ``url``."""

    url: str = Field(description="Where to post the form.")
    fields: dict[str, str] = Field(description="Form fields, sent before the file.")


class OntologyEnumEntry(CamelModel):
    id: str = Field(description="Case-sensitive value stored in records.")
    display_name: str = Field(description=FIELD_DESCRIPTION_DISPLAY_NAME)
    comment: str = Field(description=FIELD_DESCRIPTION_COMMENT)


class OntologyProperty(CamelModel):
    """Property of an ontology class (``Ontology.describe``)."""

    range: str = Field(description="Local name of the range.")
    display_name: str = Field(description=FIELD_DESCRIPTION_DISPLAY_NAME)
    comment: str = Field(description=FIELD_DESCRIPTION_COMMENT)
    enum: list[str] | list[OntologyEnumEntry] = Field(
        description="Allowed strings or entries with an id and label. Empty if unrestricted."
    )
    multiple: bool | None = Field(
        description="True for a list, false for a single value, null if unspecified. Multiple links also accept a single target id."
    )
    link: bool = Field(description="The value is the id of a record.")
    edge: EdgeType | None = Field(
        description="Kind of link: parent (the record's parent) or simple. Null if the property is no link."
    )
    delete_with_parent: bool = Field(
        description="Whether deleting the parent deletes the record too."
    )
    max_per_parent: int | None = Field(
        description="Most records of the class one parent may have through this link, null for any."
    )
    nested: bool = Field(description="Whether value is a nested node.")
    identity: bool = Field(description="Whether values name the record.")
    search: list[SearchMode] = Field(description="How values are searched.")


class OntologyClass(CamelModel):
    """A class of the ontology (``Ontology.describe``)."""

    display_name: str = Field(description=FIELD_DESCRIPTION_DISPLAY_NAME)
    comment: str = Field(description=FIELD_DESCRIPTION_COMMENT)
    record: bool = Field(description="Whether stored as records.")
    anchor: bool = Field(
        description="Whether class search results are grouped by this class."
    )
    file: bool = Field(description="Whether records carry an uploaded file.")
    guideline: bool = Field(description="Whether records are global guidelines.")
    extractable: bool = Field(
        description="Whether document import extracts records of this class."
    )
    properties: dict[str, OntologyProperty] = Field(
        description="In ontology file order."
    )


class OntologyDescription(CamelModel):
    """Response of ``GET /ontology/schema``."""

    version: str = Field(description="Ontology content hash.")
    classes: dict[str, OntologyClass] = Field(description="Sorted by name.")


class AnswerStatus(StrEnum):
    """End status of a request."""

    ANSWERED = "answered"
    """Produced answer with at least one fact citation."""
    NO_GROUNDED_ANSWER = "no_grounded_answer"
    """Refused to answer. Nothing is close enough to request, or LLM could not answer from found facts."""
    RETRIEVED = "retrieved"
    """Only retrieved facts, no answer was generated. No LLM is configured, or failed."""


class NoAnswerReason(StrEnum):
    """Reason for why request led to no answer."""

    NOTHING_CLOSE = "nothing_close"
    """No stored value is close enough to the request (semantic and lexical)."""
    NOT_GROUNDED = "not_grounded"
    """LLM cited no given fact, or claims facts don't cover request."""
    LLM_UNAVAILABLE = "llm_unavailable"
    """No LLM configured."""
    LLM_FAILED = "llm_failed"
    """LLM failure, e.g. wrong reply schema."""


class AnswerFact(CamelModel):
    """Numbered fact the LLM got."""

    number: int = Field(ge=1, description="Fact number, cited as [n] in the answer.")
    record_id: str = Field(description="Record the fact comes from.")
    cls: str = Field(description="Class of the record.")
    anchor_id: str | None = Field(description="Anchor the fact is about, null if none.")
    text: str = Field(description="Fact text as the LLM got it.")
    cited: bool = Field(description="Whether the answer cites the fact.")


class Answer(CamelModel):
    """Response of ``POST /answers``."""

    status: AnswerStatus = Field(
        description="End status of a request. Handle unknowns like no_grounded_answer."
    )
    answer: str | None = Field(
        description="Answer with [n] fact citations. Null if request had no answer."
    )
    reason: NoAnswerReason | None = Field(
        description="Why answer is null. Otherwise null."
    )
    facts: list[AnswerFact] = Field(
        description="Found knowledge facts. Also when refused, numbered from 1."
    )
    index_complete: bool = Field(
        description="True when stored embeddings are up-to-date. False while (re-)embedding."
    )
