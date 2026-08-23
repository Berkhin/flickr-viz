"""Packaging a corpus selection as a ZIP of the original JPEGs.

A manifest tells a researcher *which* images they selected;
:mod:`app.services.export_service` already does that. This service hands over
the pixels — the thing you actually need to train on a re-partitioned subset
without re-downloading Flickr8k and re-deriving the split.

A separate module rather than a fifth format on ``ExportService``: that file is
already at the ~300-line mark CLAUDE.md §5.3 calls a split signal, and the two
differ in kind — one yields ``str``, this yields ``bytes``. It **composes**
``ExportService`` rather than reimplementing it, reusing
:meth:`~app.services.export_service.ExportService.iter_records` for the four
selection modes and :func:`~app.services.export_service.render_csv` for the
in-archive manifest.

Framework-agnostic by contract (CLAUDE.md §4.1): it yields bytes and raises a
domain error; the route is what knows about 413 and ``Content-Disposition``.

Verified on this machine (Python 3.12.13) before being relied on:

* ``zipfile.ZipFile`` accepts a non-seekable, write-only sink and streams to it.
  A sink exposing ``write`` / ``flush`` / ``tell`` and ``seekable() -> False``
  produced a valid archive emitted across many chunks.
* ``ZIP_STORED``, not ``ZIP_DEFLATED``: JPEGs are already compressed, and
  deflate would burn CPU on this Intel-only box for essentially nothing.
* Starlette 1.6.0's ``GZipMiddleware`` lists ``application/zip`` in
  ``DEFAULT_EXCLUDED_CONTENT_TYPES``, so the stream is passed through
  untouched and no ``Content-Encoding`` workaround is needed.
"""

from __future__ import annotations

import logging
import zipfile
from collections.abc import AsyncIterator, Sequence
from functools import partial
from pathlib import Path
from typing import Final

import anyio.to_thread

from app.exceptions import ArchiveTooLargeError
from app.models.domain import ExportRecord, ImageFilter
from app.repositories.image_repository import ImageRepository
from app.services.export_service import ExportService, render_csv

LOGGER: Final = logging.getLogger(__name__)

#: Name of the manifest embedded in every archive. Keeping the captions with
#: the pixels is the point: a directory of JPEGs alone loses everything the
#: dataset is actually for.
MANIFEST_NAME: Final = "manifest.csv"

#: Written only when at least one selected file could not be read. Kept out of
#: the manifest so that ``manifest.csv`` always describes exactly what the
#: archive contains, which is what a manifest is for.
SKIPPED_NAME: Final = "skipped.csv"


class _StreamSink:
    """A write-only, non-seekable sink that buffers one chunk at a time.

    :class:`zipfile.ZipFile` writes through this instead of to a file, and the
    generator drains the buffer between writes so a gigabyte archive never
    accumulates in memory.
    """

    def __init__(self) -> None:
        """Start empty at offset zero."""
        self._buffer = bytearray()
        self._offset = 0

    def write(self, data: bytes, /) -> int:
        """Append bytes, returning how many were taken.

        The parameter is positional-only to match typeshed's ``_ZipWritable``
        protocol, which is what lets :class:`zipfile.ZipFile` accept this sink
        under ``mypy --strict``.

        Args:
            data: Bytes from the zip writer.

        Returns:
            The number of bytes accepted.
        """
        self._buffer += data
        self._offset += len(data)
        return len(data)

    def flush(self) -> None:
        """No-op: there is nothing below this sink to flush to."""

    def close(self) -> None:
        """No-op, required by typeshed's ``_ZipWritable`` protocol.

        ``ZipFile`` does not actually call it for a sink it did not open — it
        only closes handles it created itself — but the method has to exist for
        the protocol to match.
        """

    def tell(self) -> int:
        """Return the number of bytes written so far.

        ``zipfile`` uses this to record entry offsets, which is why the sink
        tracks it rather than relying on the buffer's length.
        """
        return self._offset

    def seekable(self) -> bool:
        """Report that seeking is impossible, which selects streaming mode."""
        return False

    def drain(self) -> bytes:
        """Take everything buffered so far, leaving the sink empty."""
        chunk = bytes(self._buffer)
        self._buffer.clear()
        return chunk


class ArchiveService:
    """Streams the current selection as a ZIP of original JPEGs."""

    def __init__(
        self,
        export_service: ExportService,
        repository: ImageRepository,
        images_dir: Path,
        max_images: int,
    ) -> None:
        """Bind the service to its record source and the image directory.

        Args:
            export_service: Supplies the selected records, by the same four
                modes the manifest endpoint uses.
            repository: Consulted only to size a filtered selection before
                streaming, so the cap can be enforced without reading a file.
            images_dir: Directory the JPEGs are read from.
            max_images: Ceiling on one archive.
        """
        self._export_service = export_service
        self._repository = repository
        self._images_dir = images_dir
        self._max_images = max_images

    async def stream(
        self,
        *,
        image_filter: ImageFilter,
        image_ids: Sequence[str] | None = None,
        query: str | None = None,
        similar_to_image_id: str | None = None,
        limit: int,
    ) -> AsyncIterator[bytes]:
        """Yield a ZIP of the selected images plus a manifest.

        The cap is checked **before the first byte**, by
        :meth:`count_selection`. Once a streaming response has started there is
        no way to turn a problem into a status code, and truncating silently
        would produce a short archive that looks complete — the worst outcome
        available.

        A file that cannot be read mid-stream is skipped, logged, and listed in
        ``skipped.csv`` inside the archive. By then the response is committed,
        so reporting it in-band is the only honest option left.

        Args:
            image_filter: Narrowing for the ranked and whole-slice modes.
            image_ids: Explicit selection, highest precedence.
            query: Free-text query for a ranked archive.
            similar_to_image_id: Archive this image's neighbours, ranked.
            limit: Row ceiling for the ranked modes.

        Yields:
            Chunks of the archive, in order.
        """
        records = self._export_service.iter_records(
            image_filter=image_filter,
            image_ids=None if image_ids is None else list(dict.fromkeys(image_ids)),
            query=query,
            similar_to_image_id=similar_to_image_id,
            limit=limit,
        )

        sink = _StreamSink()
        included: list[ExportRecord] = []
        skipped: list[tuple[str, str, str]] = []
        seen: set[str] = set()

        with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as archive:
            async for record in records:
                # An explicit selection can repeat an id; zipfile would emit a
                # duplicate-name warning and a confusing archive.
                if record.image.id in seen:
                    continue
                seen.add(record.image.id)

                payload = await self._read_image(record.image.file_name)
                if payload is None:
                    skipped.append((record.image.id, record.image.file_name, "unreadable"))
                    continue

                archive.writestr(record.image.file_name, payload)
                included.append(record)
                chunk = sink.drain()
                if chunk:
                    yield chunk

            # Written last, from rows accumulated while streaming: a zip entry
            # is one `writestr`, so the rows are joined first. At the cap that
            # is a few thousand short lines and trivially small.
            archive.writestr(MANIFEST_NAME, await _render_manifest(included))
            if skipped:
                archive.writestr(SKIPPED_NAME, _render_skipped(skipped))
                LOGGER.warning("Archive skipped %d unreadable file(s)", len(skipped))

        remaining = sink.drain()
        if remaining:
            yield remaining

    async def count_selection(
        self,
        *,
        image_filter: ImageFilter,
        image_ids: Sequence[str] | None,
        query: str | None,
        similar_to_image_id: str | None,
        limit: int,
    ) -> int:
        """Count what the selection would contain, without reading any image.

        Mirrors the precedence in
        :meth:`~app.services.export_service.ExportService.iter_records`, because
        the number checked against the cap has to be the number that would be
        written.

        Args:
            image_filter: Narrowing for the ranked and whole-slice modes.
            image_ids: Explicit selection, highest precedence.
            query: Free-text query.
            similar_to_image_id: Neighbour ranking.
            limit: Row ceiling for the ranked modes.

        Returns:
            The number of images the archive would hold, at most.
        """
        if image_ids:
            return len(set(image_ids))
        if query is not None or similar_to_image_id is not None:
            return limit
        return await anyio.to_thread.run_sync(partial(self._repository.count, image_filter))

    async def ensure_within_cap(
        self,
        *,
        image_filter: ImageFilter,
        image_ids: Sequence[str] | None,
        query: str | None,
        similar_to_image_id: str | None,
        limit: int,
    ) -> None:
        """Raise if the selection exceeds the archive ceiling.

        Args:
            image_filter: Narrowing for the ranked and whole-slice modes.
            image_ids: Explicit selection.
            query: Free-text query.
            similar_to_image_id: Neighbour ranking.
            limit: Row ceiling for the ranked modes.

        Raises:
            ArchiveTooLargeError: If the selection is larger than the cap.
        """
        count = await self.count_selection(
            image_filter=image_filter,
            image_ids=image_ids,
            query=query,
            similar_to_image_id=similar_to_image_id,
            limit=limit,
        )
        if count > self._max_images:
            raise ArchiveTooLargeError(count, self._max_images)

    async def _read_image(self, file_name: str) -> bytes | None:
        """Read one JPEG off disk, or ``None`` when it cannot be read.

        ``file_name`` comes from the index rather than from the request, but it
        is still resolved against the images directory and rejected if it lands
        outside — defence in depth, exactly as ``escape_like_pattern`` is for
        the caption filter.

        Args:
            file_name: Basename recorded in the index.

        Returns:
            The file's bytes, or ``None`` if it is missing or escapes the
            images directory.
        """
        path = (self._images_dir / file_name).resolve()
        if not path.is_relative_to(self._images_dir.resolve()):
            LOGGER.warning(
                "Refusing to archive %r: resolves outside the images directory", file_name
            )
            return None
        try:
            return await anyio.to_thread.run_sync(path.read_bytes)
        except OSError as error:
            LOGGER.warning("Skipping %r in archive: %s", file_name, error)
            return None


async def _as_async(records: Sequence[ExportRecord]) -> AsyncIterator[ExportRecord]:
    """Adapt an already-materialised list to the async iterator the renderer wants."""
    for record in records:
        yield record


async def _render_manifest(records: Sequence[ExportRecord]) -> str:
    """Render the in-archive manifest for the images actually written.

    Args:
        records: The records whose files made it into the archive.

    Returns:
        The complete CSV document.
    """
    chunks = [chunk async for chunk in render_csv(_as_async(records))]
    return "".join(chunks)


def _render_skipped(skipped: Sequence[tuple[str, str, str]]) -> str:
    """Render the list of files that could not be archived.

    Args:
        skipped: Triples of id, file name and reason.

    Returns:
        A small CSV document.
    """
    lines = ["id,file_name,reason"]
    lines += [f"{image_id},{file_name},{reason}" for image_id, file_name, reason in skipped]
    return "\n".join(lines) + "\n"
