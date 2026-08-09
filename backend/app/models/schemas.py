"""Pydantic v2 request/response models — the API's public contract.

These DTOs are the shape the React client sees, and they are kept separate from
the internal domain models in :mod:`app.models.domain` (CLAUDE.md §4.1). The
concrete divergence: every image DTO carries an ``image_url`` the client can
drop straight into ``<img src>``, which is a transport concern the storage
layer has no business knowing about.

The validation bounds below are module-level ``Final`` constants rather than
literals buried in ``Field`` calls, so the limits are greppable and stated once.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Final
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.domain import DatasetStats, ImageDetail, ImagePage, ImageSummary, SearchHit

#: Longest accepted search string. CLIP's text encoder truncates at 77 tokens,
#: so anything beyond a short phrase is silently ignored by the model anyway;
#: this bound just stops a caller from posting a megabyte to find that out.
MAX_QUERY_LENGTH: Final = 500

DEFAULT_SEARCH_LIMIT: Final = 20
MAX_SEARCH_LIMIT: Final = 100

DEFAULT_PAGE_SIZE: Final = 50
MAX_PAGE_SIZE: Final = 200

#: Ids are filename stems from the ingestion script. Constraining them to this
#: charset at the edge means a crafted id can never reach the store's filter
#: expression or be joined onto a filesystem path.
IMAGE_ID_PATTERN: Final = r"^[A-Za-z0-9._-]+$"

ImageId = Annotated[str, StringConstraints(pattern=IMAGE_ID_PATTERN, min_length=1, max_length=128)]


def _build_image_url(file_name: str, images_url_prefix: str) -> str:
    """Compose the browser-facing URL for a stored image.

    Args:
        file_name: Basename under the images directory.
        images_url_prefix: Mount point of the static files app.

    Returns:
        A root-relative URL. Relative rather than absolute so the same response
        works behind the Vite dev proxy and when the API is hit directly.
    """
    return f"{images_url_prefix.rstrip('/')}/{quote(file_name)}"


class _ApiModel(BaseModel):
    """Base for every DTO on the wire.

    ``frozen=True`` is declared once here rather than on each model: a DTO is
    built, serialized and discarded, so nothing has a reason to mutate one.
    Pydantic v2 merges ``model_config`` into subclasses — verified against the
    installed pydantic 2.13.4 — so a subclass adding its own key (see
    :class:`SearchRequest`) keeps this one.
    """

    model_config = ConfigDict(frozen=True)


class ImageSummaryResponse(_ApiModel):
    """An image as it appears in a grid or list view."""

    id: str = Field(description="Flickr photo id.")
    file_name: str = Field(description="Basename of the JPEG on disk.")
    split: str = Field(description="Dataset split the image belongs to.")
    image_url: str = Field(description="Root-relative URL serving the full-size JPEG.")

    @classmethod
    def from_domain(cls, summary: ImageSummary, images_url_prefix: str) -> ImageSummaryResponse:
        """Map an internal summary onto its wire representation."""
        return cls(
            id=summary.id,
            file_name=summary.file_name,
            split=summary.split,
            image_url=_build_image_url(summary.file_name, images_url_prefix),
        )


class ImageDetailResponse(_ApiModel):
    """A single image with all of its reference captions."""

    id: str = Field(description="Flickr photo id.")
    file_name: str = Field(description="Basename of the JPEG on disk.")
    split: str = Field(description="Dataset split the image belongs to.")
    image_url: str = Field(description="Root-relative URL serving the full-size JPEG.")
    captions: list[str] = Field(description="Human reference captions, normally five.")
    caption_count: int = Field(description="Number of captions present on this record.")

    @classmethod
    def from_domain(cls, detail: ImageDetail, images_url_prefix: str) -> ImageDetailResponse:
        """Map an internal detail record onto its wire representation."""
        return cls(
            id=detail.id,
            file_name=detail.file_name,
            split=detail.split,
            image_url=_build_image_url(detail.file_name, images_url_prefix),
            captions=detail.captions,
            caption_count=len(detail.captions),
        )


class ImagePageResponse(_ApiModel):
    """One page of image summaries, with the totals a paginator needs."""

    items: list[ImageSummaryResponse]
    total: int = Field(description="Images in the whole corpus, not just this page.")
    offset: int = Field(description="Echo of the requested offset.")
    limit: int = Field(description="Echo of the requested limit.")
    has_more: bool = Field(description="True when further pages follow this one.")

    @classmethod
    def from_domain(cls, page: ImagePage, images_url_prefix: str) -> ImagePageResponse:
        """Map an internal page onto its wire representation."""
        return cls(
            items=[
                ImageSummaryResponse.from_domain(item, images_url_prefix) for item in page.items
            ],
            total=page.total,
            offset=page.offset,
            limit=page.limit,
            has_more=page.offset + len(page.items) < page.total,
        )


class DatasetStatsResponse(_ApiModel):
    """Corpus-level counts for the researcher dashboard."""

    total_images: int = Field(description="Total rows in the index.")
    images_by_split: dict[str, int] = Field(
        description="Row count per split. Only splits present in the index are listed."
    )

    @classmethod
    def from_domain(cls, stats: DatasetStats) -> DatasetStatsResponse:
        """Map internal statistics onto their wire representation."""
        return cls(total_images=stats.total_images, images_by_split=stats.images_by_split)


class SearchRequest(_ApiModel):
    """A natural-language query against the CLIP index."""

    #: Merged onto the base's ``frozen=True``. Unknown fields are rejected so a
    #: client that misspells ``limit`` gets a 422 rather than a silent default.
    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_LENGTH),
    ] = Field(description="Free-text description of the images to retrieve.")
    limit: int = Field(
        default=DEFAULT_SEARCH_LIMIT,
        ge=1,
        le=MAX_SEARCH_LIMIT,
        description="Maximum number of ranked results to return.",
    )


class SearchResultResponse(_ApiModel):
    """One ranked hit: the matched image plus its similarity to the query."""

    image: ImageDetailResponse
    score: float = Field(
        description="Cosine similarity to the query in [-1, 1]; higher is a closer match."
    )

    @classmethod
    def from_domain(cls, hit: SearchHit, images_url_prefix: str) -> SearchResultResponse:
        """Map an internal hit onto its wire representation."""
        return cls(
            image=ImageDetailResponse.from_domain(hit.image, images_url_prefix),
            score=hit.score,
        )


class SearchResponse(_ApiModel):
    """The full ranked result set for one query."""

    query: str = Field(description="The query as it was interpreted, after trimming.")
    count: int = Field(description="Number of results returned.")
    results: list[SearchResultResponse]

    @classmethod
    def from_domain(
        cls,
        query: str,
        hits: Sequence[SearchHit],
        images_url_prefix: str,
    ) -> SearchResponse:
        """Map a ranked hit list onto its wire representation.

        Present so the search route maps its result with a single call, like
        every dataset route does, rather than assembling the payload itself.

        Args:
            query: The query as the schema interpreted it, after trimming.
            hits: Hits in the order the service ranked them.
            images_url_prefix: Mount point of the static files app.

        Returns:
            The serialisable result set, with ``count`` derived from ``hits``.
        """
        return cls(
            query=query,
            count=len(hits),
            results=[SearchResultResponse.from_domain(hit, images_url_prefix) for hit in hits],
        )


class ErrorResponse(_ApiModel):
    """Body returned with a 4xx status, declared so it appears in the schema."""

    detail: str = Field(description="Human-readable explanation of the failure.")
