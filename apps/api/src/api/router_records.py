from enum import StrEnum
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    Header,
    Path,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.router_builder import ApiRouterBuilder
from db.session import get_session, get_sessions, run_write
from model import (
    NO_FILE,
    FileUpload,
    RecordChanges,
    RecordNode,
    Records,
    RecordsDeleted,
    RecordToReview,
    RecordView,
    RecordWritten,
)
from model.problem import Problem
from model.response import RecordNodeWithScore
from services import Record
from services.catalog import (
    CatalogService,
    CreatedRecord,
    DeletedRecords,
    UploadStates,
)
from services.ograg.service import OgRagService
from services.uploads import Upload, UploadStatus

RECORD_ID_PATTERN: str = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
RECORD_ID_MAX_LENGTH: int = 200
ETAG_HEADER: str = "ETag"
WEAK_TAG_PREFIX: str = "W/"  # never matches If-Match (RFC 9110)


class Include(StrEnum):
    """Extras ``GET /records`` computes per record."""

    STATUS = "status"
    CHILDREN = "children"
    UPLOAD = "upload"


INCLUDE_NAMES: str = "|".join(Include)
INCLUDE_PATTERN: str = rf"^({INCLUDE_NAMES})(,({INCLUDE_NAMES}))*$"

RESPONSE_DETAIL_200_PUT: str = "Successfully stored record including validation drops."
RESPONSE_DETAIL_201_POST: str = "The new record's id including validation drops."
RESPONSE_DETAIL_200_PATCH: str = (
    "Successfully changed record including validation drops."
)
RESPONSE_DETAIL_200_GET_ALL: str = "All records sorted by their id."
RESPONSE_DETAIL_200_QUERY: str = (
    "Records matching the query sorted by similarity score."
)
RESPONSE_DETAIL_200_GET_REVIEW: str = "Records marked for manual user review."
RESPONSE_DETAIL_200_GET: str = "Requested record."
RESPONSE_DETAIL_200_DELETE: str = (
    "Successfully deleted record including record ids marked for review."
)
RESPONSE_DETAIL_404: str = "No such record."
RESPONSE_DETAIL_409: str = "Concurrent write. Please try again."
RESPONSE_DESCRIPTION_409: str = (
    "Concurrent write, or a file of the record is being processed. Please try again."
)
RESPONSE_DETAIL_422_INVALID_ONTOLOGY: str = "Invalid record, enum value or cardinality, missing link target, or unstorable value."
RESPONSE_DETAIL_422_INVALID_REQUEST: str = "Request validation failed."
RESPONSE_DETAIL_422_DELETE: str = (
    "Request validation failed, or a remaining record would lose a required link."
)
RESPONSE_DETAIL_412: str = "Record changed since the If-Match version. Read it again."
DESCRIPTION_IF_MATCH: str = (
    'Record version last read, e.g. "1234". Without it, nothing is checked.'
)

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": Problem, "description": RESPONSE_DETAIL_404},
    422: {"model": Problem, "description": RESPONSE_DETAIL_422_INVALID_REQUEST},
}
PRECONDITION_FAILED: dict[int | str, dict[str, Any]] = {
    412: {"model": Problem, "description": RESPONSE_DETAIL_412},
}


v1_records_router: APIRouter = (
    ApiRouterBuilder().version("v1").add_tags(["records"]).build()
)


def get_service(request: Request) -> OgRagService:
    return request.app.state.ograg


def get_catalog(request: Request) -> CatalogService:
    return request.app.state.catalog


def get_include(
    include: Annotated[
        str | None,
        Query(
            pattern=INCLUDE_PATTERN,
            description="Comma-separated extras per record.",
        ),
    ] = None,
) -> set[Include]:
    return set() if include is None else {Include(name) for name in include.split(",")}


def get_expected_versions(
    if_match: Annotated[str | None, Header(description=DESCRIPTION_IF_MATCH)] = None,
) -> list[str] | None:
    """Returns the versions in ``If-Match`` without weak tags, ``None`` without the header."""
    if if_match is None:
        return None
    tags: list[str] = [tag.strip() for tag in if_match.split(",")]
    return [tag.strip('"') for tag in tags if not tag.startswith(WEAK_TAG_PREFIX)]


Service = Annotated[OgRagService, Depends(get_service)]
Catalog = Annotated[CatalogService, Depends(get_catalog)]
Session = Annotated[AsyncSession, Depends(get_session)]
Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessions)]
Includes = Annotated[set[Include], Depends(get_include)]
ExpectedVersions = Annotated[list[str] | None, Depends(get_expected_versions)]
RecordId = Annotated[
    str,
    Path(alias="recordId", pattern=RECORD_ID_PATTERN, max_length=RECORD_ID_MAX_LENGTH),
]


@v1_records_router.post(
    "/records",
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"model": RecordWritten, "description": RESPONSE_DETAIL_201_POST},
        422: {
            "model": Problem,
            "description": RESPONSE_DETAIL_422_INVALID_ONTOLOGY,
        },
        409: {"model": Problem, "description": RESPONSE_DETAIL_409},
    },
)
async def post_record(
    node: Annotated[RecordNode, Body()],
    catalog: Catalog,
    sessions: Sessions,
    response: Response,
) -> RecordWritten:
    """Creates a record with a generated id. Links hold target ids.

    A sent ``@id`` is ignored.
    """
    created: CreatedRecord = await run_write(
        sessions, lambda session: catalog.create_record(session, node.to_node())
    )
    return _to_written(created.record, created.warnings, response)


@v1_records_router.put(
    "/records/{recordId}",
    responses={
        200: {"model": RecordWritten, "description": RESPONSE_DETAIL_200_PUT},
        422: {
            "model": Problem,
            "description": RESPONSE_DETAIL_422_INVALID_ONTOLOGY,
        },
        409: {
            "model": Problem,
            "description": RESPONSE_DETAIL_409,
        },
        **PRECONDITION_FAILED,
    },
)
async def put_record(
    record_id: RecordId,
    node: Annotated[RecordNode, Body()],
    service: Service,
    catalog: Catalog,
    sessions: Sessions,
    expected_versions: ExpectedVersions,
    response: Response,
) -> RecordWritten:
    """PUTs a record. Links hold target ids.

    ``@id`` is ``record_id``.
    Link targets must already exist.
    """

    async def write_record(session: AsyncSession) -> tuple[list[str], Record]:
        warnings: list[str] = await service.upsert_record(
            record_id, node.to_node(), session, expected_versions
        )
        return warnings, await catalog.get_record(session, record_id)

    warnings: list[str]
    written: Record
    warnings, written = await run_write(sessions, write_record)
    return _to_written(written, warnings, response)


@v1_records_router.patch(
    "/records/{recordId}",
    responses={
        200: {"model": RecordWritten, "description": RESPONSE_DETAIL_200_PATCH},
        404: {"model": Problem, "description": RESPONSE_DETAIL_404},
        422: {
            "model": Problem,
            "description": RESPONSE_DETAIL_422_INVALID_ONTOLOGY,
        },
        409: {"model": Problem, "description": RESPONSE_DETAIL_409},
        **PRECONDITION_FAILED,
    },
)
async def patch_record(
    record_id: RecordId,
    changes: Annotated[RecordChanges, Body()],
    catalog: Catalog,
    sessions: Sessions,
    expected_versions: ExpectedVersions,
    response: Response,
) -> RecordWritten:
    """Executes JSON Merge Patch (https://www.rfc-editor.org/info/rfc7396/).
    Whole record is validated again as with PUT.
    """

    async def write_record(session: AsyncSession) -> tuple[list[str], Record]:
        warnings: list[str] = await catalog.update_record(
            session, record_id, changes.root, expected_versions
        )
        return warnings, await catalog.get_record(session, record_id)

    warnings: list[str]
    written: Record
    warnings, written = await run_write(sessions, write_record)
    return _to_written(written, warnings, response)


@v1_records_router.get(
    "/records",
    response_model_exclude_unset=True,
    responses={
        # model comes from the return type, a union listed twice otherwise
        200: {"description": RESPONSE_DETAIL_200_GET_ALL},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_INVALID_REQUEST},
    },
)
async def get_records(
    catalog: Catalog,
    session: Session,
    include: Includes,
    cls: Annotated[str | None, Query(description="Only records of this class.")] = None,
    parent_id: Annotated[
        str | None,
        Query(
            alias="parentId",
            description="Only records with a parent link to this parent id.",
        ),
    ] = None,
) -> Records | list[RecordView]:
    """All validated records by id. WARNING: reads EVERY record."""
    found: list[Record] = await catalog.get_records(session, cls, parent_id)
    if not include:
        return Records([to_node(rec) for rec in found])
    return await _to_views(catalog, session, found, include)


@v1_records_router.get(
    "/records/query",
    response_model_exclude_unset=True,
    responses={
        200: {"description": RESPONSE_DETAIL_200_QUERY},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_INVALID_REQUEST},
    },
)
async def query_records(
    catalog: Catalog,
    session: Session,
    include: Includes,
    query: Annotated[
        str, Query(description="Only records matching this query lexically.")
    ],
    cls: Annotated[str | None, Query(description="Only records of this class.")] = None,
    limit: Annotated[
        int | None, Query(description="Maximum number of records to return.")
    ] = None,
) -> list[RecordNodeWithScore] | list[RecordView]:
    """Query records by a search term."""
    found: list[tuple[Record, float]] = await catalog.query_records(
        session, query, cls, limit
    )
    if not include:
        return [
            RecordNodeWithScore(record=to_node(record), similarity_score=score)
            for record, score in found
        ]

    records: list[Record] = [record for record, score in found]
    scores: list[float] = [score for record, score in found]
    return await _to_views(catalog, session, records, include, scores)


@v1_records_router.get(
    "/records/review",
    responses={
        200: {
            "model": list[RecordToReview],
            "description": RESPONSE_DETAIL_200_GET_REVIEW,
        },
    },
)
async def get_records_to_review(
    service: Service, session: Session
) -> list[RecordToReview]:
    """Returns records that lost their last parent link and await review."""
    return [
        RecordToReview(
            id=rec.id,
            review=rec.review,
            record=RecordNode.model_validate(rec.graph),
            version=rec.version,
        )
        for rec in await service.get_records_to_review(session)
    ]


# keep this route under ``/records/review``, otherwise 'review' is interpreted as a ``{recordId}``
@v1_records_router.get(
    "/records/{recordId}",
    response_model_exclude_unset=True,
    responses={
        200: {"description": RESPONSE_DETAIL_200_GET},
        **NOT_FOUND,
    },
)
async def get_record(
    record_id: RecordId,
    catalog: Catalog,
    session: Session,
    include: Includes,
    response: Response,
) -> RecordNode | RecordView:
    """Returns validated record. Links hold target ids."""
    record: Record = await catalog.get_record(session, record_id)
    response.headers[ETAG_HEADER] = to_etag(record.version)
    if not include:
        return to_node(record)
    return (await _to_views(catalog, session, [record], include))[0]


@v1_records_router.delete(
    "/records/{recordId}",
    responses={
        200: {"model": RecordsDeleted, "description": RESPONSE_DETAIL_200_DELETE},
        409: {
            "model": Problem,
            "description": RESPONSE_DESCRIPTION_409,
        },
        **NOT_FOUND,
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_DELETE},
        **PRECONDITION_FAILED,
    },
)
async def delete_record(
    record_id: RecordId,
    catalog: Catalog,
    sessions: Sessions,
    background_tasks: BackgroundTasks,
    expected_versions: ExpectedVersions,
    delete_orphans: Annotated[bool, Query(alias="deleteOrphans")] = False,
) -> RecordsDeleted:
    """Deletes a record and unlinks it everywhere.

    Records left without a parent link are also deleted if ``delete_orphans`` is ``True``, otherwise marked for review.
    Records whose parent link is marked ``og:deleteWithParent`` are deleted with it.
    Deletion fails with 422 if a remaining record would lose a required link.
    """
    deleted: DeletedRecords = await run_write(
        sessions,
        lambda session: catalog.delete_record(
            session, record_id, delete_orphans, expected_versions
        ),
    )
    background_tasks.add_task(catalog.delete_source_folders, deleted.source_keys)
    return RecordsDeleted(
        deleted_ids=deleted.deleted_ids, marked_ids=deleted.marked_ids
    )


async def _to_views(
    catalog: CatalogService,
    session: Session,
    found: list[Record],
    include: set[Include],
    similarity_scores: list[float] | None = None,
) -> list[RecordView]:
    states: UploadStates = (
        await catalog.get_upload_states(session, found)
        if Include.STATUS in include or Include.UPLOAD in include
        else UploadStates(uploads={}, statuses={}, queue_positions={})
    )
    children: dict[str, list[Record]] = (
        await catalog.get_children_by_parent_id(session, found)
        if Include.CHILDREN in include
        else {}
    )
    return [
        _to_view(
            catalog,
            rec,
            include,
            states,
            children,
            similarity_scores[i] if similarity_scores else None,
        )
        for i, rec in enumerate(found)
    ]


def _to_view(
    catalog: CatalogService,
    record: Record,
    include: set[Include],
    states: UploadStates,
    children: dict[str, list[Record]],
    similarity_score: float | None = None,
) -> RecordView:
    view = RecordView(record=to_node(record), version=record.version)
    if Include.STATUS in include and catalog.has_status(record):
        file_status: UploadStatus | None = states.statuses.get(record.id)
        view.status = NO_FILE if file_status is None else file_status
        view.queue_position = states.queue_positions.get(record.id)
    if Include.CHILDREN in include:
        view.children = [to_node(child) for child in children.get(record.id, [])]
    if Include.UPLOAD in include and catalog.is_file_record(record):
        upload: Upload | None = states.uploads.get(record.id)
        view.upload = (
            None
            if upload is None
            else to_file_upload(upload, states.queue_positions.get(record.id))
        )
    if similarity_score is not None:
        view.similarity_score = similarity_score
    return view


def to_node(record: Record) -> RecordNode:
    return RecordNode.model_validate(record.graph)


def to_etag(version: str) -> str:
    """Returns ``version`` as entity tag, e.g. ``"1234"``."""
    return f'"{version}"'


def _to_written(
    record: Record, warnings: list[str], response: Response
) -> RecordWritten:
    response.headers[ETAG_HEADER] = to_etag(record.version)
    return RecordWritten(id=record.id, warnings=warnings, version=record.version)


def to_file_upload(upload: Upload, queue_position: int | None = None) -> FileUpload:
    return FileUpload(
        id=upload.file_id,
        status=upload.status,
        error_code=upload.error_code,
        size_bytes=upload.size_bytes,
        created_at=upload.created_at,
        updated_at=upload.updated_at,
        has_model=upload.model_key is not None,
        up_axis=upload.up_axis,
        queue_position=queue_position,
    )
