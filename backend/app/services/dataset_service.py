"""Business logic for browsing the corpus.

Framework-agnostic by contract (CLAUDE.md §4.1): nothing here imports FastAPI or
touches a ``Request``, so the whole layer is unit-testable without an HTTP
client.

Every method is ``async`` but the work underneath is blocking — LanceDB's client
is synchronous. Calls are pushed onto anyio's worker-thread pool so a scan can
never stall the event loop while other requests are in flight.
"""

from __future__ import annotations

from functools import partial

import anyio.to_thread

from app.exceptions import ImageNotFoundError
from app.models.domain import (
    DatasetStats,
    ImageFilter,
    ImagePage,
    InspectedImage,
)
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.image_repository import ImageRepository
from app.services.collection_service import CollectionService


class DatasetService:
    """Read-side operations over the ingested Flickr8k index."""

    def __init__(
        self,
        repository: ImageRepository,
        collections: CollectionService,
        analysis: AnalysisRepository | None = None,
    ) -> None:
        """Bind the service to its sources.

        Args:
            repository: Source of image records.
            collections: The user's partition overlay, used to stamp each
                record's effective collection.
            analysis: Data-quality measurements, when the offline pass has been
                run. Optional throughout: every method below degrades to the
                pre-analysis answer rather than failing.
        """
        self._repository = repository
        self._collections = collections
        self._analysis = analysis

    async def get_stats(self) -> DatasetStats:
        """Compute corpus-level counts for the dashboard.

        ``images_by_split`` and ``images_by_collection`` are reported side by
        side on purpose: the first is the dataset's own partition and never
        moves, the second is the researcher's. Seeing them diverge is how a
        re-partition stays legible instead of quietly redefining what "test set"
        means.

        Returns:
            Total row count plus per-split and per-collection breakdowns.
        """
        total = await anyio.to_thread.run_sync(self._repository.count)
        by_split = await anyio.to_thread.run_sync(self._repository.count_by_split)
        by_collection = await self._collections.size_by_collection()
        return DatasetStats(
            total_images=total,
            images_by_split=by_split,
            images_by_collection=by_collection,
            near_duplicate_images=(
                None if self._analysis is None else len(self._analysis.ids_for("near-duplicate"))
            ),
            cross_split_duplicate_pairs=(
                None if self._analysis is None else self._analysis.cross_split_pair_count
            ),
            caption_retrieval=None if self._analysis is None else self._analysis.caption_retrieval,
        )

    async def list_images(
        self,
        *,
        offset: int,
        limit: int,
        image_filter: ImageFilter | None = None,
    ) -> ImagePage:
        """Return one page of image summaries.

        Totals are fetched alongside the page because a grid needs them to size
        its scrollbar and to report how much of the corpus survived the filter,
        and both counts are cheap at this scale.

        Args:
            offset: Rows to skip; must be non-negative.
            limit: Maximum rows to return; must be positive.
            image_filter: Narrowing to apply to both the page and its total.

        Returns:
            The requested window, the matching total that paginates it, and the
            unfiltered corpus total.

        Raises:
            ValueError: If ``offset`` is negative or ``limit`` is not positive.
                Bounds are also enforced by the route's query-parameter schema;
                this guards the service's own contract for non-HTTP callers.
        """
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if limit < 1:
            raise ValueError("limit must be positive")

        rows = await anyio.to_thread.run_sync(
            partial(
                self._repository.list_summaries,
                offset=offset,
                limit=limit,
                image_filter=image_filter,
            )
        )
        overlay = await self._collections.overlay()
        items = [overlay.decorate_summary(summary) for summary in rows]
        corpus_total = await anyio.to_thread.run_sync(self._repository.count)
        # Only pay for the second scan when a filter could actually change the
        # answer; unfiltered, the two counts are the same number by definition.
        total = (
            corpus_total
            if image_filter is None or image_filter.is_empty
            else await anyio.to_thread.run_sync(partial(self._repository.count, image_filter))
        )
        return ImagePage(
            items=items,
            total=total,
            corpus_total=corpus_total,
            offset=offset,
            limit=limit,
        )

    async def get_image(self, image_id: str) -> InspectedImage:
        """Fetch a single image with its captions and its measurements.

        Args:
            image_id: Flickr photo id.

        Returns:
            The full record, with quality measurements attached when they
            exist. A missing analysis leaves ``analysis`` ``None`` rather than
            failing: inspecting an image must not depend on an optional
            offline step.

        Raises:
            ImageNotFoundError: If no row carries that id. The route maps this
                to a 404; the service stays free of HTTP semantics.
        """
        detail = await anyio.to_thread.run_sync(self._repository.get_by_id, image_id)
        if detail is None:
            raise ImageNotFoundError(image_id)
        overlay = await self._collections.overlay()
        return InspectedImage(
            detail=overlay.decorate_detail(detail),
            analysis=None if self._analysis is None else self._analysis.get(image_id),
        )
