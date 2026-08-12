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

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.domain import (
    CaptionRetrieval,
    DatasetStats,
    ExportFormat,
    ImageAnalysis,
    ImageDetail,
    ImageFilter,
    ImagePage,
    ImageSummary,
    InspectedImage,
    Projection,
    ProjectionPoint,
    QualityFlag,
    SearchHit,
)

#: Longest accepted search string. CLIP's text encoder truncates at 77 tokens,
#: so anything beyond a short phrase is silently ignored by the model anyway;
#: this bound just stops a caller from posting a megabyte to find that out.
MAX_QUERY_LENGTH: Final = 500

DEFAULT_SEARCH_LIMIT: Final = 20
MAX_SEARCH_LIMIT: Final = 100

DEFAULT_PAGE_SIZE: Final = 50
MAX_PAGE_SIZE: Final = 200

#: Ceiling on an explicit export selection. A box drawn on the projection can
#: cover thousands of points; this bounds the resulting request body and the
#: ``IN`` list it becomes, and is far above any selection a person makes by hand.
MAX_EXPORT_IDS: Final = 5000

#: Ceiling on a *ranked* export. Higher than ``MAX_SEARCH_LIMIT`` because an
#: export is a file being written once, not a grid being rendered — but still
#: bounded, since past a point a ranking is no longer a ranking.
MAX_EXPORT_ROWS: Final = 1000
DEFAULT_EXPORT_ROWS: Final = 100

#: Ids are filename stems from the ingestion script. Constraining them to this
#: charset at the edge means a crafted id can never reach the store's filter
#: expression or be joined onto a filesystem path.
IMAGE_ID_PATTERN: Final = r"^[A-Za-z0-9._-]+$"

ImageId = Annotated[str, StringConstraints(pattern=IMAGE_ID_PATTERN, min_length=1, max_length=128)]

#: Split names are data, not a fixed enum: a ``--limit``ed ingestion run holds
#: only ``train``, and nothing stops the pipeline from being pointed at a corpus
#: with different names. So the constraint is a shape, not a membership test —
#: it exists to keep a crafted value out of the store's filter expression, and
#: an unknown-but-well-formed split simply matches nothing.
SPLIT_NAME_PATTERN: Final = r"^[a-z]+$"

#: Longest accepted caption substring. Generous for a keyword or short phrase,
#: which is what this filter is for; the semantic search handles sentences.
MAX_CAPTION_FILTER_LENGTH: Final = 100

SplitName = Annotated[
    str, StringConstraints(pattern=SPLIT_NAME_PATTERN, min_length=1, max_length=32)
]
CaptionNeedle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CAPTION_FILTER_LENGTH),
]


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


class ImageAnalysisResponse(_ApiModel):
    """What the offline data-quality pass measured about one image."""

    nearest_neighbour_id: str = Field(description="Most similar other image in the corpus.")
    nearest_neighbour_similarity: float = Field(
        description="Cosine to it. Near 1.0 is a duplicate or a re-shoot; the corpus median "
        "is about 0.83."
    )
    caption_rank: int | None = Field(
        description="Median position of this image when each of its own captions is used as a "
        "query. 1 is perfect. Null when the caption pass was skipped."
    )

    @classmethod
    def from_domain(cls, analysis: ImageAnalysis) -> ImageAnalysisResponse:
        """Map internal measurements onto their wire representation."""
        return cls(
            nearest_neighbour_id=analysis.nearest_neighbour_id,
            nearest_neighbour_similarity=analysis.nearest_neighbour_similarity,
            caption_rank=analysis.caption_rank,
        )


class InspectedImageResponse(_ApiModel):
    """One image with its captions and, when computed, its quality measurements."""

    image: ImageDetailResponse
    analysis: ImageAnalysisResponse | None = Field(
        description="Null when no analysis artefact exists, which is the normal state before "
        "scripts/analyze.py has been run."
    )

    @classmethod
    def from_domain(
        cls, inspected: InspectedImage, images_url_prefix: str
    ) -> InspectedImageResponse:
        """Map an inspected image onto its wire representation."""
        return cls(
            image=ImageDetailResponse.from_domain(inspected.detail, images_url_prefix),
            analysis=(
                None
                if inspected.analysis is None
                else ImageAnalysisResponse.from_domain(inspected.analysis)
            ),
        )


class CaptionRetrievalResponse(_ApiModel):
    """How well the corpus's own captions retrieve their images."""

    recall_at_1: float = Field(description="Fraction of captions whose image ranks first.")
    recall_at_5: float = Field(description="Fraction ranking in the top five.")
    recall_at_10: float = Field(description="Fraction ranking in the top ten.")
    captions: int = Field(description="Captions the figures were computed over.")

    @classmethod
    def from_domain(cls, retrieval: CaptionRetrieval) -> CaptionRetrievalResponse:
        """Map internal recall figures onto their wire representation."""
        return cls(
            recall_at_1=retrieval.recall_at_1,
            recall_at_5=retrieval.recall_at_5,
            recall_at_10=retrieval.recall_at_10,
            captions=retrieval.captions,
        )


class ImagePageResponse(_ApiModel):
    """One page of image summaries, with the totals a paginator needs."""

    items: list[ImageSummaryResponse]
    total: int = Field(description="Images matching the active filter; this is what paginates.")
    corpus_total: int = Field(
        description="Images in the whole index, ignoring the filter. Equals total when unfiltered."
    )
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
            corpus_total=page.corpus_total,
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
    projection_available: bool = Field(
        description="Whether GET /projection will succeed. Lets the client hide the map view "
        "instead of discovering its absence through a failed request."
    )
    analysis_available: bool = Field(
        description="Whether the data-quality artefact exists. Gates the quality filters the "
        "same way projection_available gates the map."
    )
    near_duplicate_images: int | None = Field(
        default=None, description="Images appearing in at least one near-duplicate pair."
    )
    cross_split_duplicate_pairs: int | None = Field(
        default=None,
        description="Near-duplicate pairs spanning two splits — the evaluation-leakage count.",
    )
    caption_retrieval: CaptionRetrievalResponse | None = Field(
        default=None, description="Corpus recall of its own captions, if it was measured."
    )

    @classmethod
    def from_domain(
        cls,
        stats: DatasetStats,
        *,
        projection_available: bool,
        analysis_available: bool,
    ) -> DatasetStatsResponse:
        """Map internal statistics onto their wire representation."""
        return cls(
            total_images=stats.total_images,
            images_by_split=stats.images_by_split,
            projection_available=projection_available,
            analysis_available=analysis_available,
            near_duplicate_images=stats.near_duplicate_images,
            cross_split_duplicate_pairs=stats.cross_split_duplicate_pairs,
            caption_retrieval=(
                None
                if stats.caption_retrieval is None
                else CaptionRetrievalResponse.from_domain(stats.caption_retrieval)
            ),
        )


class ProjectionPointResponse(_ApiModel):
    """One image's position on the embedding map.

    Deliberately lean: no ``file_name`` and no ``image_url``, because this
    payload carries every image in the corpus and those two fields would add
    roughly half a megabyte of near-identical strings. The client fetches the
    full record — URL and captions together — from ``/dataset/{id}`` when the
    user actually hovers a point, reusing a cache the inspector already fills.
    """

    id: str = Field(description="Flickr photo id.")
    split: str = Field(description="Dataset split, for colouring the map.")
    x: float = Field(description="Horizontal position, normalised to about [-1, 1].")
    y: float = Field(description="Vertical position, on the same scale as x.")
    matches: bool = Field(description="Whether this image satisfies the active filter.")

    @classmethod
    def from_domain(cls, point: ProjectionPoint) -> ProjectionPointResponse:
        """Map an internal point onto its wire representation."""
        return cls(id=point.id, split=point.split, x=point.x, y=point.y, matches=point.matches)


class ProjectionResponse(_ApiModel):
    """The whole embedding map, with what a reader needs to interpret it."""

    method: str = Field(description="Projection algorithm: pca or tsne.")
    count: int = Field(description="Points returned — every projected image, filtered or not.")
    match_count: int = Field(description="How many of them satisfy the active filter.")
    explained_variance_ratio: list[float] | None = Field(
        description="Share of total variance per component, for PCA. Null for t-SNE, where the "
        "quantity is undefined. Low values mean the map shows broad structure, not clusters."
    )
    points: list[ProjectionPointResponse]

    @classmethod
    def from_domain(cls, projection: Projection) -> ProjectionResponse:
        """Map an internal projection onto its wire representation."""
        ratio = projection.explained_variance_ratio
        return cls(
            method=projection.method,
            count=len(projection.points),
            match_count=projection.match_count,
            explained_variance_ratio=None if ratio is None else list(ratio),
            points=[ProjectionPointResponse.from_domain(point) for point in projection.points],
        )


class SearchRequest(_ApiModel):
    """A natural-language query against the CLIP index."""

    #: Merged onto the base's ``frozen=True``. Unknown fields are rejected so a
    #: client that misspells ``limit`` gets a 422 rather than a silent default.
    model_config = ConfigDict(extra="forbid")

    query: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_LENGTH),
        ]
        | None
    ) = Field(default=None, description="Free-text description of the images to retrieve.")
    image_id: ImageId | None = Field(
        default=None,
        description="Search by example instead: rank images by similarity to this one. Costs no "
        "inference at all — the image's embedding is already in the index.",
    )
    limit: int = Field(
        default=DEFAULT_SEARCH_LIMIT,
        ge=1,
        le=MAX_SEARCH_LIMIT,
        description="Maximum number of ranked results to return.",
    )
    splits: list[SplitName] = Field(
        default_factory=list,
        description="Restrict ranking to these splits. Empty means every split.",
    )
    caption_contains: CaptionNeedle | None = Field(
        default=None,
        description="Restrict ranking to images with this substring in a caption.",
    )
    quality_flag: QualityFlag | None = Field(
        default=None, description="Restrict ranking to a data-quality finding."
    )

    @model_validator(mode="after")
    def _exactly_one_target(self) -> SearchRequest:
        """Require exactly one of ``query`` and ``image_id``.

        Enforced here rather than by branching in the service: neither is
        individually required, but a request with both is ambiguous and one
        with neither has nothing to rank against. Making that a 422 keeps the
        service free of a case that cannot be answered.

        Raises:
            ValueError: If both or neither field is set.
        """
        if (self.query is None) == (self.image_id is None):
            raise ValueError("Provide exactly one of 'query' or 'image_id'")
        return self

    def to_filter(self) -> ImageFilter:
        """Project the narrowing fields onto the domain filter type.

        Keeps the route free of translation: it hands the service a domain
        object, never a bag of request fields.
        """
        return ImageFilter(
            splits=tuple(self.splits),
            caption_contains=self.caption_contains,
            quality_flag=self.quality_flag,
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


class ExportRequest(_ApiModel):
    """A manifest to generate from the current selection.

    Three mutually exclusive sources, in precedence order:

    1. ``ids`` — the exact images the user selected.
    2. ``query`` — a ranked export, re-run server-side so the file corresponds
       to a reproducible query rather than to whatever the UI had loaded.
    3. neither — every image matching the filter.

    The filter applies to cases 2 and 3. It is deliberately *not* re-applied to
    an explicit id list: the user picked those images, and quietly dropping some
    of them because a filter moved underneath would be a surprise.
    """

    model_config = ConfigDict(extra="forbid")

    format: ExportFormat = Field(
        default="csv",
        description="csv for spreadsheets and pandas; jsonl to keep captions as a list.",
    )
    ids: Annotated[list[ImageId], Field(max_length=MAX_EXPORT_IDS)] = Field(
        default_factory=list,
        description="Explicit selection, exported in the order given. Wins over query and filter.",
    )
    query: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_LENGTH),
        ]
        | None
    ) = Field(default=None, description="Free-text query for a ranked export with scores.")
    limit: int = Field(
        default=DEFAULT_EXPORT_ROWS,
        ge=1,
        le=MAX_EXPORT_ROWS,
        description="Row ceiling for a ranked export. Ignored by the other two modes.",
    )
    splits: list[SplitName] = Field(
        default_factory=list,
        description="Restrict to these splits. Empty means every split.",
    )
    caption_contains: CaptionNeedle | None = Field(
        default=None,
        description="Restrict to images with this substring in a caption.",
    )
    quality_flag: QualityFlag | None = Field(
        default=None, description="Restrict to a data-quality finding."
    )
    image_id: ImageId | None = Field(
        default=None,
        description="Export the neighbours of this image, ranked. Mutually exclusive with query.",
    )

    @model_validator(mode="after")
    def _one_ranking_target_at_most(self) -> ExportRequest:
        """Reject a request that asks for two different rankings at once.

        Raises:
            ValueError: If both ``query`` and ``image_id`` are set.
        """
        if self.query is not None and self.image_id is not None:
            raise ValueError("Provide at most one of 'query' or 'image_id'")
        return self

    def to_filter(self) -> ImageFilter:
        """Project the narrowing fields onto the domain filter type."""
        return ImageFilter(
            splits=tuple(self.splits),
            caption_contains=self.caption_contains,
            quality_flag=self.quality_flag,
        )


class ErrorResponse(_ApiModel):
    """Body returned with a 4xx status, declared so it appears in the schema."""

    detail: str = Field(description="Human-readable explanation of the failure.")
