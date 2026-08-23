"""Business logic for the user's partition of the corpus.

Framework-agnostic by contract (CLAUDE.md §4.1). This is the layer that composes
the two stores the overlay model needs: the immutable corpus index, which knows
each image's ground-truth split, and the mutable collection store, which knows
which images the researcher has moved. Neither repository knows about the other,
and keeping the join here is what lets each stay a single-purpose module.

Every repository call underneath is blocking, so all of them are pushed onto
anyio's worker-thread pool, matching the convention in the other services.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

import anyio.to_thread

from app.exceptions import CollectionMoveTooLargeError, CollectionNotFoundError
from app.models.domain import Collection, CollectionOverlay, ImageFilter
from app.repositories.collection_repository import CollectionRepository
from app.repositories.image_repository import ImageRepository


class CollectionService:
    """Create, rename, delete and populate the researcher's collections."""

    def __init__(
        self,
        repository: ImageRepository,
        collections: CollectionRepository,
        max_move_images: int,
    ) -> None:
        """Bind the service to both stores.

        Args:
            repository: The corpus index, consulted for ground-truth splits and
                to validate that a moved id actually exists.
            collections: The overlay store.
            max_move_images: Ceiling on how many images one move may re-assign.
                Applied to both channels rather than to the request body,
                because the cost is the override rows a move leaves behind.
        """
        self._repository = repository
        self._collections = collections
        self._max_move_images = max_move_images

    async def overlay(self) -> CollectionOverlay:
        """Read the current override state.

        Returns:
            The overrides, read fresh — the store changes while the process
            runs, so this must never be cached across requests.
        """
        return await anyio.to_thread.run_sync(self._collections.overlay)

    async def list_collections(self) -> list[Collection]:
        """List every collection with its effective size.

        Returns:
            Built-in collections first, then user ones, each with the number of
            images currently in it.
        """
        sizes = await self.size_by_collection()
        return await anyio.to_thread.run_sync(partial(self._collections.list_collections, sizes))

    async def size_by_collection(self) -> dict[str, int]:
        """Count images per effective collection.

        Starts from the ground-truth split counts, then applies each override:
        one off the image's own split, one onto its target.

        **Only overrides whose image is still in the index are counted.**
        ``get_many_by_id`` omits ids that match nothing, and that omission is
        exactly the signal: re-running ingestion with different ids leaves
        orphaned override rows behind, and counting them would inflate every
        collection with images that do not exist. The orphans are otherwise
        harmless — an id in an ``IN`` list that matches no row — so they are not
        garbage-collected here, merely not counted.

        Returns:
            Row count per collection id.
        """
        counts = await anyio.to_thread.run_sync(self._repository.count_by_split)
        assignments = (await self.overlay()).assignments
        if not assignments:
            return counts

        moved_ids = list(assignments)
        known = await anyio.to_thread.run_sync(self._repository.get_many_by_id, moved_ids)
        for image_id, target in assignments.items():
            image = known.get(image_id)
            if image is None:
                continue
            counts[image.split] = counts.get(image.split, 0) - 1
            counts[target] = counts.get(target, 0) + 1
        return counts

    async def create(self, name: str) -> str:
        """Create a user collection.

        Args:
            name: Display name.

        Returns:
            The new collection's id.
        """
        return await anyio.to_thread.run_sync(self._collections.create, name)

    async def rename(self, collection_id: str, name: str) -> None:
        """Rename a user collection.

        Args:
            collection_id: Collection to rename.
            name: New display name.
        """
        await anyio.to_thread.run_sync(self._collections.rename, collection_id, name)

    async def delete(self, collection_id: str) -> None:
        """Delete a user collection, returning its images to their splits.

        Args:
            collection_id: Collection to delete.
        """
        await anyio.to_thread.run_sync(self._collections.delete, collection_id)

    async def move_matching(
        self, collection_id: str, image_filter: ImageFilter
    ) -> tuple[int, int, list[str]]:
        """Move every image a filter selects into a collection.

        The sets worth quarantining — the weak captions, the near-duplicates,
        the images whose captions mention a thing — are defined by a predicate
        and scattered across the corpus, so naming them as ids means either 200
        clicks or a rectangle that picks up the wrong images. This resolves the
        predicate to ids and hands them to :meth:`move_images` unchanged, so the
        ``{moved, unchanged, unknown}`` contract and the
        move-to-own-split-clears-the-override rule keep working exactly as they
        do for an explicit selection.

        ``unknown`` is therefore always empty here: every id came out of the
        index a moment ago. It is still reported, because the two channels
        answer with one shape.

        Counting before listing costs a second scan of a local 8 000-row table —
        milliseconds — and buys an error message that can name the real number
        instead of "more than the limit".

        Args:
            collection_id: Destination collection.
            image_filter: Narrowing, already resolved at the route boundary.

        Returns:
            The same ``(moved, unchanged, unknown)`` triple as :meth:`move_images`.

        Raises:
            CollectionMoveTooLargeError: If the filter selects more images than
                the configured ceiling.
            CollectionNotFoundError: If the destination does not exist.
        """
        count = await anyio.to_thread.run_sync(partial(self._repository.count, image_filter))
        if count > self._max_move_images:
            raise CollectionMoveTooLargeError(count, self._max_move_images)
        image_ids = await anyio.to_thread.run_sync(
            partial(self._repository.list_ids, image_filter, limit=count)
        )
        return await self.move_images(collection_id, image_ids)

    async def move_images(
        self, collection_id: str, image_ids: Sequence[str]
    ) -> tuple[int, int, list[str]]:
        """Move images into a collection.

        Ids are validated against the index rather than stored on trust: an
        override pointing at an image that does not exist would be invisible in
        the UI and would quietly lengthen every filter predicate.

        Moving an image into the built-in collection matching its **own** split
        clears the override instead of writing one. The redundant row would mean
        the same thing, but it would also put the id into ``excluded_ids`` for
        every unrelated query, and "moved back to where it started" should leave
        no trace.

        Args:
            collection_id: Destination collection.
            image_ids: Images to move.

        Returns:
            A triple of ``(moved, unchanged, unknown)`` — how many images changed
            collection, how many were already there, and the ids that are not in
            the index. Re-running the same move therefore reports everything as
            ``unchanged``, which is what makes the operation observably
            idempotent rather than merely harmless.

        Raises:
            CollectionMoveTooLargeError: If more images are named than the
                configured ceiling. Enforced here rather than only by the
                request schema, so the bound holds for every caller.
            CollectionNotFoundError: If the destination does not exist. Checked
                up front rather than left to the store, because a move whose
                every image resolves to a *reset* never reaches the store's own
                foreign key — so a typo'd destination would answer 200.
        """
        requested = list(dict.fromkeys(image_ids))
        if len(requested) > self._max_move_images:
            raise CollectionMoveTooLargeError(len(requested), self._max_move_images)
        known_collections = await anyio.to_thread.run_sync(self._collections.kinds)
        if collection_id not in known_collections:
            raise CollectionNotFoundError(collection_id)

        known = await anyio.to_thread.run_sync(self._repository.get_many_by_id, requested)
        unknown = [image_id for image_id in requested if image_id not in known]
        assignments = (await self.overlay()).assignments

        to_move: list[str] = []
        to_reset: list[str] = []
        unchanged = 0
        for image_id, image in known.items():
            if assignments.get(image_id, image.split) == collection_id:
                unchanged += 1
            elif image.split == collection_id:
                to_reset.append(image_id)
            else:
                to_move.append(image_id)

        moved = await anyio.to_thread.run_sync(
            self._collections.move_images, collection_id, to_move
        )
        moved += await anyio.to_thread.run_sync(self._collections.reset_images, to_reset)
        return moved, unchanged, unknown

    async def reset_image(self, image_id: str) -> None:
        """Drop one image's override, returning it to its ground-truth split.

        Args:
            image_id: Image to reset.
        """
        await anyio.to_thread.run_sync(self._collections.reset_images, [image_id])
