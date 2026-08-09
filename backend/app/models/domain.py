"""Internal domain models — the vocabulary shared by repositories and services.

These are deliberately distinct from the API DTOs in :mod:`app.models.schemas`
(CLAUDE.md §4.1). They describe what is *stored*: a record knows its
``file_name`` on disk but nothing about the URL a browser would fetch it from.
Turning one into the other is a presentation concern and happens at the route
boundary.

Frozen slotted dataclasses rather than Pydantic models: nothing here crosses a
trust boundary, so validation would only cost cycles on the read path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ImageSummary:
    """Minimal record for grid/list views.

    Attributes:
        id: Flickr photo id (the filename without its extension).
        file_name: Basename under the images directory.
        split: Source split — ``train``, ``validation`` or ``test``.
    """

    id: str
    file_name: str
    split: str


@dataclass(frozen=True, slots=True)
class ImageDetail:
    """A single image with its full set of reference captions.

    Attributes:
        id: Flickr photo id.
        file_name: Basename under the images directory.
        split: Source split.
        captions: The human reference captions, in dataset column order.
            Flickr8k supplies five; blank ones were dropped at ingestion, so
            treat the count as "usually five", not "always five".
    """

    id: str
    file_name: str
    split: str
    captions: list[str]


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked result of a vector query.

    Attributes:
        image: The matched record, captions included.
        score: Cosine similarity in ``[-1, 1]``, higher is better. Derived from
            LanceDB's ``_distance`` at the repository boundary so nothing above
            it has to know the store reports a distance rather than a score.
    """

    image: ImageDetail
    score: float


@dataclass(frozen=True, slots=True)
class DatasetStats:
    """Corpus-level counts for the researcher dashboard.

    Attributes:
        total_images: Rows in the index.
        images_by_split: Row count per split. Only splits actually present are
            listed — a ``--limit``ed ingestion run may contain just ``train``.
    """

    total_images: int
    images_by_split: dict[str, int]


@dataclass(frozen=True, slots=True)
class ImagePage:
    """One page of summaries plus the totals a paginator needs.

    Attributes:
        items: Summaries for the requested window.
        total: Row count of the whole corpus, not of this page.
        offset: Echo of the requested offset.
        limit: Echo of the requested limit.
    """

    items: list[ImageSummary]
    total: int
    offset: int
    limit: int
