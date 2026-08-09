"""Semantic search endpoint.

POST rather than GET: the query is a body-shaped input that will grow options
(split filter, image→image search) and, more practically, a GET would invite
caching of results that depend on the index rather than the URL alone.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SearchServiceDep, SettingsDep
from app.models.schemas import SearchRequest, SearchResponse, SearchResultResponse

router = APIRouter(tags=["search"])


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="Text→image semantic search over the CLIP index",
)
async def search_images(
    payload: SearchRequest,
    service: SearchServiceDep,
    settings: SettingsDep,
) -> SearchResponse:
    """Rank images by CLIP similarity to a natural-language query."""
    hits = await service.search(payload.query, payload.limit)
    return SearchResponse(
        query=payload.query,
        count=len(hits),
        results=[SearchResultResponse.from_domain(hit, settings.images_url_prefix) for hit in hits],
    )
