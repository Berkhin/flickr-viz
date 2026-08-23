"""Manifest download endpoint.

POST rather than GET because the request carries a selection: a box drawn on the
projection can be thousands of ids, which no URL should have to hold. The reply
is a file, so this is also the one route that returns something other than JSON.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api.deps import ArchiveServiceDep, ExportServiceDep, FilterResolverDep
from app.exceptions import ArchiveTooLargeError
from app.models.domain import ExportFormat
from app.models.schemas import ErrorResponse, ExportRequest, ImageArchiveRequest

router = APIRouter(tags=["export"])

#: Media types per format. ``application/x-ndjson`` is the registered type for
#: newline-delimited JSON; ``application/json`` would be wrong, since the body
#: is a sequence of documents rather than one.
_MEDIA_TYPES: Final[dict[ExportFormat, str]] = {
    "csv": "text/csv; charset=utf-8",
    "jsonl": "application/x-ndjson; charset=utf-8",
}

#: Media type for the image archive. Starlette's GZipMiddleware excludes this
#: type by default, so the stream is not pointlessly re-compressed.
_ARCHIVE_MEDIA_TYPE: Final = "application/zip"

_FILENAME_STEM: Final = "flickr8k-export"


@router.post(
    "/export",
    summary="Download the current selection as CSV or JSONL",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/csv": {}, "application/x-ndjson": {}},
            "description": "The manifest, streamed as it is generated.",
        }
    },
)
async def export_images(
    payload: ExportRequest,
    service: ExportServiceDep,
    resolve_filter: FilterResolverDep,
) -> StreamingResponse:
    """Stream a manifest of the selected images.

    The response is generated lazily rather than buffered: a whole-corpus export
    is 8 000 records with five captions each, and there is no reason to hold all
    of it in memory before the first byte goes out.
    """
    stream = service.stream(
        export_format=payload.format,
        image_filter=resolve_filter(payload.to_filter()),
        image_ids=payload.ids,
        query=payload.query,
        similar_to_image_id=payload.image_id,
        limit=payload.limit,
    )
    return StreamingResponse(
        stream,
        media_type=_MEDIA_TYPES[payload.format],
        headers={
            # Suggested only: the browser client names the file itself, which
            # keeps this header out of the CORS `expose_headers` list. It is set
            # anyway so that curl -OJ and the OpenAPI "try it out" button behave.
            "Content-Disposition": f'attachment; filename="{_FILENAME_STEM}.{payload.format}"'
        },
    )


# A distinct path from "/export", so there is no route-ordering trap here: the
# two never compete for the same match.
@router.post(
    "/export/images",
    summary="Download the selected images as a ZIP of original JPEGs",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"application/zip": {}},
            "description": "The archive, streamed as it is built.",
        },
        # Declared so the over-cap failure is in the OpenAPI schema; without it
        # the client has no contract for the one error this route can return.
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ErrorResponse},
    },
)
async def export_image_archive(
    payload: ImageArchiveRequest,
    service: ArchiveServiceDep,
    resolve_filter: FilterResolverDep,
) -> StreamingResponse:
    """Stream a ZIP of the selected images, with a manifest inside.

    The size check happens before the response starts, because a
    ``StreamingResponse`` that has already sent its status line cannot be turned
    into a 413 afterwards.

    Raises:
        HTTPException: 413 when the selection exceeds the configured ceiling.
    """
    image_filter = resolve_filter(payload.to_filter())
    try:
        await service.ensure_within_cap(
            image_filter=image_filter,
            image_ids=payload.ids,
            query=payload.query,
            similar_to_image_id=payload.image_id,
            limit=payload.limit,
        )
    except ArchiveTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(error),
        ) from error

    return StreamingResponse(
        service.stream(
            image_filter=image_filter,
            image_ids=payload.ids,
            query=payload.query,
            similar_to_image_id=payload.image_id,
            limit=payload.limit,
        ),
        media_type=_ARCHIVE_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{_FILENAME_STEM}.zip"'},
    )
