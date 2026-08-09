"""The only module in the application that talks to LanceDB.

Everything above this layer works in terms of :mod:`app.models.domain` types and
never sees a table handle, a query builder or a ``_distance`` column
(CLAUDE.md §4.1).

All methods here are **blocking**. LanceDB's Python client is synchronous and a
brute-force scan is CPU work, so callers in the service layer push these onto a
worker thread rather than running them on the event loop.

Verified against the installed versions on this machine — lancedb 0.25.3,
pyarrow 25.0.0, Python 3.12.13 — by introspecting the real table rather than
recalling an API (CLAUDE.md §6):

* ``Table.search(vector).metric("cosine")`` — ``metric`` accepts
  ``Literal["l2", "cosine", "dot"]``.
* ``LanceEmptyQueryBuilder`` (``search()`` with no argument) exposes
  ``where`` / ``select`` / ``limit`` / ``offset``, which is what backs
  pagination and id lookup.
* Scoring queries project ``_distance``. 0.25.3 auto-adds it and logs a
  deprecation warning when a projection omits it, so it is requested
  explicitly below — that silences the warning today and keeps the behaviour
  correct when the auto-projection is removed.
"""

from __future__ import annotations

import logging
from collections import Counter
from pathlib import Path
from typing import Any, Final, cast

import lancedb
import numpy as np
from numpy.typing import NDArray

from app.exceptions import DatasetUnavailableError
from app.models.domain import ImageDetail, ImageSummary, SearchHit

LOGGER: Final = logging.getLogger(__name__)

_SUMMARY_COLUMNS: Final = ["id", "file_name", "split"]
_DETAIL_COLUMNS: Final = ["id", "file_name", "split", "captions"]

#: LanceDB reports similarity as a distance; with the cosine metric that is
#: ``1 - cosine_similarity``. The ingestion script writes unit-length vectors
#: and the query encoder normalizes too, so inverting it is exact rather than
#: an approximation.
_DISTANCE_COLUMN: Final = "_distance"


def _escape_sql_literal(value: str) -> str:
    """Escape a string for inclusion in a LanceDB filter expression.

    Ids are already constrained to a safe charset by the request schema; this
    is defence in depth for the one place a caller-supplied string reaches a
    query expression. SQL string literals escape a quote by doubling it.

    Args:
        value: Raw value to embed between single quotes.

    Returns:
        The value with embedded single quotes doubled.
    """
    return value.replace("'", "''")


class ImageRepository:
    """Read-only access to the ingested Flickr8k index.

    The API never writes: the table is produced offline by ``scripts/ingest.py``
    (CLAUDE.md §4.2), so this class exposes queries only.
    """

    def __init__(self, table: Any) -> None:  # noqa: ANN401 - lancedb ships no py.typed
        """Wrap an already-open LanceDB table.

        Prefer :meth:`open`; this constructor exists so tests can inject a
        double without a database on disk.

        Args:
            table: An open ``lancedb.table.Table``.
        """
        self._table = table

    @classmethod
    def open(cls, lancedb_dir: Path, table_name: str) -> ImageRepository:
        """Connect to the embedded database and open the images table.

        Args:
            lancedb_dir: Directory backing the embedded database.
            table_name: Table written by the ingestion script.

        Returns:
            A repository bound to that table.

        Raises:
            DatasetUnavailableError: If the directory or table is absent — i.e.
                ingestion has not been run against this ``data/`` directory.
        """
        if not lancedb_dir.is_dir():
            raise DatasetUnavailableError(
                f"LanceDB directory {lancedb_dir} does not exist. "
                "Run `python scripts/ingest.py` first."
            )

        connection = lancedb.connect(lancedb_dir)
        if table_name not in connection.table_names():
            raise DatasetUnavailableError(
                f"Table {table_name!r} not found in {lancedb_dir}. "
                "Run `python scripts/ingest.py` first."
            )

        table = connection.open_table(table_name)
        LOGGER.info("Opened LanceDB table %r (%d rows)", table_name, table.count_rows())
        return cls(table)

    def close(self) -> None:
        """Release the table handle.

        lancedb 0.25.3 exposes no ``close()`` on either the connection or the
        table — the embedded store holds no socket and releases its file
        handles when the object is collected. Dropping the reference is
        therefore the whole of teardown; this method exists so the lifespan has
        an explicit, honest place to do it.
        """
        self._table = None

    def count(self) -> int:
        """Return the number of images in the index."""
        return int(self._require_table().count_rows())

    def count_by_split(self) -> dict[str, int]:
        """Return the number of images per split.

        Projects the ``split`` column alone and tallies it in Python. At
        Flickr8k's scale (~8k rows) that reads a few hundred kilobytes; pulling
        whole rows would drag every 512-d vector along for a count.

        Returns:
            Split name to row count, ordered most-populous first. Splits absent
            from the index are absent from the mapping — a ``--limit``ed
            ingestion run legitimately contains only ``train``.
        """
        table = self._require_table()
        projection = table.search().select(["split"]).limit(None).to_arrow()
        splits = cast(list[str], projection.column("split").to_pylist())
        return dict(Counter(splits).most_common())

    def list_summaries(self, *, offset: int, limit: int) -> list[ImageSummary]:
        """Return one page of image summaries.

        Ordering is the table's scan order, which for this append-only index is
        the order ``scripts/ingest.py`` wrote rows in (train, then validation,
        then test). Verified stable across repeated calls on the installed
        version. That is a property of a static, never-compacted table rather
        than a sort guarantee from LanceDB — it holds precisely because the API
        is a pure reader, and would need an explicit sort key if the index ever
        became writable at runtime.

        Args:
            offset: Rows to skip. Callers validate it is non-negative.
            limit: Maximum rows to return.

        Returns:
            Summaries for the requested window; shorter than ``limit`` at the
            end of the corpus, empty past it.
        """
        table = self._require_table()
        rows = table.search().select(_SUMMARY_COLUMNS).offset(offset).limit(limit).to_list()
        return [_to_summary(row) for row in cast(list[dict[str, Any]], rows)]

    def get_by_id(self, image_id: str) -> ImageDetail | None:
        """Fetch one image with its captions.

        Args:
            image_id: Flickr photo id.

        Returns:
            The record, or ``None`` if no row carries that id.
        """
        table = self._require_table()
        rows = (
            table.search()
            .where(f"id = '{_escape_sql_literal(image_id)}'")
            .select(_DETAIL_COLUMNS)
            .limit(1)
            .to_list()
        )
        typed_rows = cast(list[dict[str, Any]], rows)
        if not typed_rows:
            return None
        return _to_detail(typed_rows[0])

    def search_by_vector(self, vector: NDArray[np.float32], limit: int) -> list[SearchHit]:
        """Rank images by cosine similarity to a query vector.

        No ANN index exists by design (see the closing note in
        ``scripts/ingest.py``): at ~8k rows an exact brute-force scan over
        8k x 512 float32 is single-digit milliseconds and lossless, whereas
        IVF_PQ at this scale would quantize vectors for no latency win. This
        call therefore returns exact nearest neighbours.

        Args:
            vector: Unit-length query embedding in CLIP's shared space.
            limit: Maximum hits to return.

        Returns:
            Hits ordered by decreasing similarity.
        """
        table = self._require_table()
        rows = (
            table.search(vector)
            .metric("cosine")
            .select([*_DETAIL_COLUMNS, _DISTANCE_COLUMN])
            .limit(limit)
            .to_list()
        )
        return [_to_hit(row) for row in cast(list[dict[str, Any]], rows)]

    def _require_table(self) -> Any:  # noqa: ANN401 - lancedb ships no py.typed
        """Return the open table, or fail loudly if it was already closed."""
        if self._table is None:
            raise DatasetUnavailableError("Repository has been closed")
        return self._table


def _to_summary(row: dict[str, Any]) -> ImageSummary:
    """Build a summary from one projected LanceDB row."""
    return ImageSummary(
        id=str(row["id"]),
        file_name=str(row["file_name"]),
        split=str(row["split"]),
    )


def _to_detail(row: dict[str, Any]) -> ImageDetail:
    """Build a detail record from one projected LanceDB row."""
    captions = cast(list[Any], row.get("captions") or [])
    return ImageDetail(
        id=str(row["id"]),
        file_name=str(row["file_name"]),
        split=str(row["split"]),
        captions=[str(caption) for caption in captions],
    )


def _to_hit(row: dict[str, Any]) -> SearchHit:
    """Build a ranked hit, converting cosine distance back to similarity."""
    distance = float(row[_DISTANCE_COLUMN])
    return SearchHit(image=_to_detail(row), score=1.0 - distance)
