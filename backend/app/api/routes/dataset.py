"""Dataset browsing endpoints.

HTTP concerns only (CLAUDE.md §4.1): validate input, call exactly one service,
map the domain result onto a response model, pick a status code. No LanceDB, no
filesystem, no ranking logic.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status

from app.api.deps import DatasetServiceDep, SettingsDep
from app.exceptions import ImageNotFoundError
from app.models.schemas import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    DatasetStatsResponse,
    ErrorResponse,
    ImageDetailResponse,
    ImageId,
    ImagePageResponse,
)

router = APIRouter(prefix="/dataset", tags=["dataset"])


# Registered before "/{image_id}": FastAPI matches routes in declaration order,
# so a dynamic segment declared first would swallow "stats" as an id.
@router.get(
    "/stats",
    response_model=DatasetStatsResponse,
    summary="Corpus-level counts",
)
async def get_dataset_stats(service: DatasetServiceDep) -> DatasetStatsResponse:
    """Return the total image count and the per-split breakdown."""
    stats = await service.get_stats()
    return DatasetStatsResponse.from_domain(stats)


@router.get(
    "",
    response_model=ImagePageResponse,
    summary="List images (paginated)",
)
async def list_images(
    service: DatasetServiceDep,
    settings: SettingsDep,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    limit: Annotated[
        int,
        Query(ge=1, le=MAX_PAGE_SIZE, description="Maximum rows to return."),
    ] = DEFAULT_PAGE_SIZE,
) -> ImagePageResponse:
    """Return one page of image summaries plus the corpus total."""
    page = await service.list_images(offset=offset, limit=limit)
    return ImagePageResponse.from_domain(page, settings.images_url_prefix)


@router.get(
    "/{image_id}",
    response_model=ImageDetailResponse,
    summary="Image detail with all reference captions",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_image(
    service: DatasetServiceDep,
    settings: SettingsDep,
    image_id: Annotated[ImageId, Path(description="Flickr photo id.")],
) -> ImageDetailResponse:
    """Return a single image with its captions.

    Raises:
        HTTPException: 404 when the id is not in the index. This is the only
            layer that speaks HTTP; the service raises a domain error, and its
            own message is reused rather than composed a second time here.
    """
    try:
        detail = await service.get_image(image_id)
    except ImageNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    return ImageDetailResponse.from_domain(detail, settings.images_url_prefix)
