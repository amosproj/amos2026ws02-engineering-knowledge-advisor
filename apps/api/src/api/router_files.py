"""File uploads of file records, and walking the parent links: a record's tree below it and its ancestors above it."""

from enum import StrEnum
from typing import Annotated, NamedTuple

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from api.router_builder import ApiRouterBuilder
from api.router_records import (
    NOT_FOUND,
    RESPONSE_DETAIL_404,
    Catalog,
    RecordId,
    Session,
    Sessions,
    to_file_upload,
    to_node,
)
from config.settings import get_max_upload_size_bytes
from db.session import run_write
from model import (
    NO_FILE,
    FileStatus,
    FileToUpload,
    FileUpload,
    RecordAncestors,
    RecordTree,
    UploadChanges,
    UploadForm,
)
from model.problem import Problem, ProblemResponse
from services.catalog import PresignedForm, TreeNode, UploadMismatch
from services.catalog.files import PREVIEW_CONTENT_TYPE
from services.catalog.service import MAX_CATALOG_DEPTH
from services.uploads import Upload, UploadErrorCode

RESPONSE_DETAIL_200_GET_TREE: str = "Record with records below it, up to 80 levels. File records carry status and upload metadata."
RESPONSE_DETAIL_200_GET_ANCESTORS: str = "Record with its parents up to 80 levels."
RESPONSE_DETAIL_200_UPLOAD_FORM: str = "Form to upload the file with."
RESPONSE_DETAIL_202_COMPLETE: str = "File is queued for processing, or processed."
RESPONSE_DETAIL_409_UPLOAD_FORM: str = (
    "File is being processed or already ready, or a concurrent write."
)
RESPONSE_DETAIL_409_COMPLETE: str = (
    "Upload not found and file does not match, or import failed, or a concurrent write."
)
RESPONSE_DETAIL_200_PATCH_UPLOAD: str = "Changed upload."
RESPONSE_DETAIL_409_PATCH_UPLOAD: str = "File is not ready, or a concurrent write."
RESPONSE_DETAIL_422_NO_FILE: str = (
    "Request validation failed, or the record's class carries no file."
)
RESPONSE_DETAIL_413_UPLOAD_TOO_LARGE: str = (
    "File exceeds the configured maximum upload size."
)
RESPONSE_DETAIL_503: str = "File storage cannot be reached. Please try again."
ERROR_FILE_MISMATCH: str = "Uploaded file does not match the announced size."
RESPONSE_DETAIL_307_MODEL: str = (
    "Redirect to a short-lived link of the 3D model (GLB, binary glTF)."
)
RESPONSE_DETAIL_404_MODEL: str = (
    "No such record, or the file is ready without a 3D model."
)
RESPONSE_DETAIL_409_MODEL: str = (
    "File is not uploaded, still processing, or its import failed."
)
ERROR_MODEL_UNAVAILABLE: str = "The 3D model of the CAD file could not be generated."
RESPONSE_DETAIL_200_PREVIEW: str = "Preview image of the 3D model."
RESPONSE_DETAIL_404_PREVIEW: str = (
    "No such record, or the file is ready without a preview image."
)
ERROR_PREVIEW_UNAVAILABLE: str = "The CAD file has no preview image."
PREVIEW_CACHE_CONTROL: str = "private, max-age=3600"


class FileProblemCode(StrEnum):
    """Why a file of a record cannot be served."""

    MODEL_UNAVAILABLE = "model_unavailable"
    PREVIEW_UNAVAILABLE = "preview_unavailable"


class CompletedUpload(NamedTuple):
    """Outcome of ``complete_upload``: the upload with its queue position, or the mismatch."""

    result: Upload | UploadMismatch
    queue_position: int | None


v1_files_router: APIRouter = (
    ApiRouterBuilder().version("v1").add_tags(["files"]).build()
)


@v1_files_router.get(
    "/records/{recordId}/tree",
    response_model_exclude_unset=True,
    responses={
        200: {"model": RecordTree, "description": RESPONSE_DETAIL_200_GET_TREE},
        **NOT_FOUND,
    },
)
async def get_record_tree(
    record_id: RecordId,
    catalog: Catalog,
    session: Session,
    depth: Annotated[
        int | None,
        Query(
            ge=1,
            le=MAX_CATALOG_DEPTH,
            description="Levels below the record, up to 80. At most 80 if omitted.",
        ),
    ] = None,
) -> RecordTree:
    """Returns record with records linking to it through a parent link, up to 80 levels."""
    return _to_tree(await catalog.get_tree(session, record_id, depth))


@v1_files_router.get(
    "/records/{recordId}/ancestors",
    response_model_exclude_unset=True,
    responses={
        200: {
            "model": RecordAncestors,
            "description": RESPONSE_DETAIL_200_GET_ANCESTORS,
        },
        **NOT_FOUND,
    },
)
async def get_record_ancestors(
    record_id: RecordId,
    catalog: Catalog,
    session: Session,
    depth: Annotated[
        int | None,
        Query(
            ge=1,
            le=MAX_CATALOG_DEPTH,
            description="Levels above the record, up to 80. At most 80 if omitted.",
        ),
    ] = None,
) -> RecordAncestors:
    """Returns record with its parents and so on, up to 80 levels."""
    return _to_ancestors(await catalog.get_ancestors(session, record_id, depth))


@v1_files_router.post(
    "/records/{recordId}/upload-form",
    response_model=UploadForm,
    responses={
        200: {"model": UploadForm, "description": RESPONSE_DETAIL_200_UPLOAD_FORM},
        404: {"model": Problem, "description": RESPONSE_DETAIL_404},
        409: {"model": Problem, "description": RESPONSE_DETAIL_409_UPLOAD_FORM},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_NO_FILE},
        413: {"model": Problem, "description": RESPONSE_DETAIL_413_UPLOAD_TOO_LARGE},
    },
)
async def post_upload_form(
    record_id: RecordId,
    body: FileToUpload,
    catalog: Catalog,
    sessions: Sessions,
    request: Request,
    max_upload_size_bytes: Annotated[int, Depends(get_max_upload_size_bytes)],
) -> UploadForm | Response:
    """Returns form to upload the file record's file with (object storage).

    Re-upload to replace running or failed upload. Call ``POST /records/{id}/complete`` after completed upload.
    """
    if body.size > max_upload_size_bytes:
        return ProblemResponse.from_status(
            413,
            RESPONSE_DETAIL_413_UPLOAD_TOO_LARGE,
            instance=request.url.path,
        )
    form: PresignedForm = await run_write(
        sessions,
        lambda session: catalog.create_upload_form(session, record_id, body.size),
    )
    return UploadForm(url=form.url, fields=form.fields)


@v1_files_router.post(
    "/records/{recordId}/complete",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=FileUpload,
    responses={
        202: {"model": FileUpload, "description": RESPONSE_DETAIL_202_COMPLETE},
        404: {"model": Problem, "description": RESPONSE_DETAIL_404},
        409: {"model": Problem, "description": RESPONSE_DETAIL_409_COMPLETE},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_NO_FILE},
        503: {"model": Problem, "description": RESPONSE_DETAIL_503},
    },
)
async def complete_upload(
    recordId: RecordId,
    request: Request,
    catalog: Catalog,
    sessions: Sessions,
    background_tasks: BackgroundTasks,
) -> FileUpload | Response:
    """Confirms file upload and queues it for processing."""

    async def complete_file_upload(session: AsyncSession) -> CompletedUpload:
        completed: Upload | UploadMismatch = await catalog.complete_upload(
            session, recordId
        )
        if isinstance(completed, UploadMismatch):
            return CompletedUpload(completed, None)
        positions: dict[str, int] = await catalog.uploads.get_queue_positions(
            [completed.file_id], session
        )
        return CompletedUpload(completed, positions.get(completed.file_id))

    result: Upload | UploadMismatch
    queue_position: int | None
    result, queue_position = await run_write(sessions, complete_file_upload)
    if isinstance(result, UploadMismatch):
        background_tasks.add_task(catalog.delete_source_folders, [result.source_key])
        # returned, raising would roll back
        return ProblemResponse.from_status(
            409,
            ERROR_FILE_MISMATCH,
            error_code=UploadErrorCode.FILE_MISMATCH,
            instance=request.url.path,
        )
    return to_file_upload(result, queue_position)


@v1_files_router.patch(
    "/records/{recordId}/upload",
    responses={
        200: {"model": FileUpload, "description": RESPONSE_DETAIL_200_PATCH_UPLOAD},
        404: {"model": Problem, "description": RESPONSE_DETAIL_404},
        409: {"model": Problem, "description": RESPONSE_DETAIL_409_PATCH_UPLOAD},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_NO_FILE},
    },
)
async def patch_upload(
    recordId: RecordId, body: UploadChanges, catalog: Catalog, sessions: Sessions
) -> FileUpload:
    """Sets the up axis of a ready file, for every user. The 3D model itself is not changed."""
    upload: Upload = await run_write(
        sessions,
        lambda session: catalog.set_up_axis(session, recordId, body.up_axis),
    )
    return to_file_upload(upload)


@v1_files_router.get(
    "/records/{recordId}/model",
    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
    response_class=RedirectResponse,
    responses={
        307: {"description": RESPONSE_DETAIL_307_MODEL},
        404: {"model": Problem, "description": RESPONSE_DETAIL_404_MODEL},
        409: {"model": Problem, "description": RESPONSE_DETAIL_409_MODEL},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_NO_FILE},
        503: {"model": Problem, "description": RESPONSE_DETAIL_503},
    },
)
async def get_model(
    recordId: RecordId, request: Request, catalog: Catalog, session: Session
) -> Response:
    """Redirects to the 3D model (GLB) of the file record, for the 3D view.

    Each node of the model carries ``occurrenceId`` in ``extras``, matching
    ``occurrenceId`` of the assembly instances.
    """
    url: str | None = await catalog.get_model_url(session, recordId)
    if url is None:
        return ProblemResponse.from_status(
            404,
            ERROR_MODEL_UNAVAILABLE,
            error_code=FileProblemCode.MODEL_UNAVAILABLE,
            instance=request.url.path,
        )
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@v1_files_router.get(
    "/records/{recordId}/preview",
    response_class=Response,
    responses={
        200: {
            "content": {PREVIEW_CONTENT_TYPE: {}},
            "description": RESPONSE_DETAIL_200_PREVIEW,
        },
        404: {"model": Problem, "description": RESPONSE_DETAIL_404_PREVIEW},
        409: {"model": Problem, "description": RESPONSE_DETAIL_409_MODEL},
        422: {"model": Problem, "description": RESPONSE_DETAIL_422_NO_FILE},
        503: {"model": Problem, "description": RESPONSE_DETAIL_503},
    },
)
async def get_preview(
    recordId: RecordId, request: Request, catalog: Catalog, session: Session
) -> Response:
    """Returns the preview image (PNG) of the file record, rendered from its 3D model."""
    image: bytes | None = await catalog.get_preview(session, recordId)
    if image is None:
        return ProblemResponse.from_status(
            404,
            ERROR_PREVIEW_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            error_code=FileProblemCode.PREVIEW_UNAVAILABLE,
            instance=request.url.path,
        )
    return Response(
        image,
        media_type=PREVIEW_CONTENT_TYPE,
        headers={"Cache-Control": PREVIEW_CACHE_CONTROL},
    )


def _to_tree(node: TreeNode) -> RecordTree:
    tree = RecordTree(
        record=to_node(node.record),
        version=node.record.version,
        children=[_to_tree(child) for child in node.linked],
    )
    if node.has_status:
        tree.status = _get_file_status(node)
        tree.queue_position = node.queue_position
    if node.file:
        tree.upload = _get_file_upload(node)
    return tree


def _to_ancestors(node: TreeNode) -> RecordAncestors:
    ancestors = RecordAncestors(
        record=to_node(node.record),
        version=node.record.version,
        parents=[_to_ancestors(parent) for parent in node.linked],
    )
    if node.has_status:
        ancestors.status = _get_file_status(node)
        ancestors.queue_position = node.queue_position
    if node.file:
        ancestors.upload = _get_file_upload(node)
    return ancestors


def _get_file_status(node: TreeNode) -> FileStatus:
    return NO_FILE if node.status is None else node.status


def _get_file_upload(node: TreeNode) -> FileUpload | None:
    return (
        None
        if node.upload is None
        else to_file_upload(node.upload, node.queue_position)
    )
