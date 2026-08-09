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
from app.models.domain import DatasetStats, ImageDetail, ImagePage
from app.repositories.image_repository import ImageRepository


class DatasetService:
    """Read-side operations over the ingested Flickr8k index."""

    def __init__(self, repository: ImageRepository) -> None:
        """Bind the service to a repository.

        Args:
            repository: Source of image records.
        """
        self._repository = repository

    async def get_stats(self) -> DatasetStats:
        """Compute corpus-level counts for the dashboard.

        Returns:
            Total row count plus a per-split breakdown.
        """
        total = await anyio.to_thread.run_sync(self._repository.count)
        by_split = await anyio.to_thread.run_sync(self._repository.count_by_split)
        return DatasetStats(total_images=total, images_by_split=by_split)

    async def list_images(self, *, offset: int, limit: int) -> ImagePage:
        """Return one page of image summaries.

        The total is fetched alongside the page because a grid needs it to size
        its scrollbar, and ``count_rows`` on a Lance table is metadata-only —
        cheap enough not to warrant a separate round trip from the client.

        Args:
            offset: Rows to skip; must be non-negative.
            limit: Maximum rows to return; must be positive.

        Returns:
            The requested window together with the corpus total.

        Raises:
            ValueError: If ``offset`` is negative or ``limit`` is not positive.
                Bounds are also enforced by the route's query-parameter schema;
                this guards the service's own contract for non-HTTP callers.
        """
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if limit < 1:
            raise ValueError("limit must be positive")

        items = await anyio.to_thread.run_sync(
            partial(self._repository.list_summaries, offset=offset, limit=limit)
        )
        total = await anyio.to_thread.run_sync(self._repository.count)
        return ImagePage(items=items, total=total, offset=offset, limit=limit)

    async def get_image(self, image_id: str) -> ImageDetail:
        """Fetch a single image with all of its reference captions.

        Args:
            image_id: Flickr photo id.

        Returns:
            The full record.

        Raises:
            ImageNotFoundError: If no row carries that id. The route maps this
                to a 404; the service stays free of HTTP semantics.
        """
        detail = await anyio.to_thread.run_sync(self._repository.get_by_id, image_id)
        if detail is None:
            raise ImageNotFoundError(image_id)
        return detail
