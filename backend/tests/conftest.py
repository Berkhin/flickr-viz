"""Shared fixtures and in-memory doubles for the API test suite.

The suite runs with **no dataset, no LanceDB store and no CLIP weights on disk**.
Two seams are stubbed, both at the outermost edge of the application:

* ``lancedb.connect`` — replaced with a connection returning :class:`FakeTable`,
  an in-memory stand-in that implements exactly the query-builder chain
  ``ImageRepository`` calls and nothing else.
* ``app.core.lifespan.SentenceTransformer`` — replaced with
  :class:`FakeClipModel`, which maps a handful of known queries to fixed unit
  vectors.

Stubbing that far out is deliberate: everything between the HTTP boundary and
those two seams is the real code path — the lifespan, dependency wiring,
services, the repository's row→domain mapping, its distance→similarity
inversion, and Pydantic serialization. Mocking the repository or the service
instead would leave most of that untested.

**What this trades away.** :class:`FakeTable` is a hand-written approximation of
LanceDB, so it cannot catch a divergence between our assumptions and the real
store: it does not enforce vector dimensionality (the fixtures use 4-d vectors
for legibility where production uses 512), does not validate filter expressions
the way DataFusion would, and reproduces the observed scan-order and
``_distance`` semantics of lancedb 0.25.3 rather than guaranteeing them. Those
properties are verified against the real store manually — see the verification
notes in ``docs/api.md``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import numpy as np
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient
from numpy.typing import NDArray
from pytest_mock import MockerFixture

from app.core.config import get_settings
from app.main import create_app

#: Ids in Flickr8k's ``<photo-id>_<hash>`` shape, so route-level id validation
#: is exercised against realistic input rather than "abc".
DOG_ID: Final = "1000268201_693b08cb0e"
SLIDE_ID: Final = "1001773457_577c3a7d70"
CLIMB_ID: Final = "1002674143_1b742ab4b8"

MISSING_ID: Final = "9999999999_0000000000"

#: Queries the fake encoder knows. Each maps to the basis vector of the image it
#: should retrieve, which is what makes the ranking assertions meaningful rather
#: than a restatement of a canned result list.
_QUERY_VECTORS: Final[dict[str, list[float]]] = {
    "a dog running through shallow water": [1.0, 0.0, 0.0, 0.0],
    "children playing on a slide": [0.0, 1.0, 0.0, 0.0],
    "a man climbing a rock face": [0.0, 0.0, 1.0, 0.0],
}

#: Returned for any query outside the table above: equidistant from every
#: fixture image, so an unknown query still ranks deterministically.
_DEFAULT_QUERY_VECTOR: Final = [0.5, 0.5, 0.5, 0.5]

#: Matches the one filter expression the repository ever builds.
_ID_FILTER_PATTERN: Final = re.compile(r"^id = '(?P<value>.*)'$")


def _cosine_distance(left: NDArray[np.float32], right: NDArray[np.float32]) -> float:
    """Return ``1 - cosine_similarity``, the quantity LanceDB reports as ``_distance``.

    Args:
        left: Query vector.
        right: Stored image vector.

    Returns:
        Distance in ``[0, 2]``; ``0.0`` for identical directions.
    """
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator == 0.0:
        return 1.0
    return 1.0 - float(np.dot(left, right) / denominator)


class FakeQuery:
    """In-memory stand-in for a LanceDB query builder.

    Implements only the chain ``ImageRepository`` uses — ``metric``, ``where``,
    ``select``, ``offset``, ``limit``, ``to_list``, ``to_arrow`` — and rejects
    anything it does not understand, so a change in the repository that this
    double silently cannot model fails the suite instead of passing it.
    """

    def __init__(self, rows: list[dict[str, Any]], vector: NDArray[np.float32] | None) -> None:
        """Bind the builder to the table's rows and an optional query vector.

        Args:
            rows: Every row in the table, in scan order.
            vector: Query embedding for a scoring search, or ``None`` for a
                plain scan.
        """
        self._rows = rows
        self._vector = vector
        self._where: str | None = None
        self._columns: list[str] | None = None
        self._offset = 0
        self._limit: int | None = None

    def metric(self, name: str) -> FakeQuery:
        """Record the distance metric, asserting it is the one we index for."""
        if name != "cosine":
            raise AssertionError(f"Unexpected metric {name!r}; the index is cosine-only")
        return self

    def where(self, expression: str) -> FakeQuery:
        """Apply a filter expression."""
        self._where = expression
        return self

    def select(self, columns: list[str]) -> FakeQuery:
        """Restrict the projection to ``columns``."""
        self._columns = list(columns)
        return self

    def offset(self, count: int) -> FakeQuery:
        """Skip ``count`` rows."""
        self._offset = count
        return self

    def limit(self, count: int | None) -> FakeQuery:
        """Cap the result at ``count`` rows; ``None`` means unbounded."""
        self._limit = count
        return self

    def to_list(self) -> list[dict[str, Any]]:
        """Materialize the query as a list of projected row dicts."""
        return [self._project(row) for row in self._resolve()]

    def to_arrow(self) -> pa.Table:
        """Materialize the query as an Arrow table, as ``count_by_split`` expects."""
        rows = [self._project(row) for row in self._resolve()]
        columns = self._columns or []
        return pa.table({column: [row[column] for row in rows] for column in columns})

    def _resolve(self) -> list[dict[str, Any]]:
        """Apply filtering, scoring, ordering and windowing in LanceDB's order."""
        rows = self._rows
        if self._where is not None:
            rows = [row for row in rows if self._matches(row, self._where)]
        if self._vector is not None:
            scored = [(row, _cosine_distance(self._vector, row["vector"])) for row in rows]
            scored.sort(key=lambda pair: pair[1])
            rows = [{**row, "_distance": distance} for row, distance in scored]
        if self._offset:
            rows = rows[self._offset :]
        if self._limit is not None:
            rows = rows[: self._limit]
        return rows

    @staticmethod
    def _matches(row: dict[str, Any], expression: str) -> bool:
        """Evaluate the only filter shape the repository emits.

        Also undoes the repository's quote-doubling, so a test can assert that
        an id containing a quote is escaped rather than injected.

        Args:
            row: Candidate row.
            expression: Filter expression built by the repository.

        Returns:
            Whether the row satisfies the filter.

        Raises:
            AssertionError: If the expression is not an id equality filter —
                this double must never silently ignore a filter it cannot model.
        """
        match = _ID_FILTER_PATTERN.match(expression)
        if match is None:
            raise AssertionError(f"FakeTable cannot evaluate filter {expression!r}")
        return bool(row["id"] == match.group("value").replace("''", "'"))

    def _project(self, row: dict[str, Any]) -> dict[str, Any]:
        """Return only the selected columns, mirroring a real projection."""
        if self._columns is None:
            return {key: value for key, value in row.items() if key != "vector"}
        return {column: row[column] for column in self._columns}


class FakeTable:
    """In-memory stand-in for an open ``lancedb.table.Table``."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        """Store the rows this table will serve, in scan order.

        Args:
            rows: Row dicts carrying ``id``, ``file_name``, ``split``,
                ``captions`` and ``vector``.
        """
        self._rows = rows

    def count_rows(self) -> int:
        """Return the row count, as ``Table.count_rows`` does."""
        return len(self._rows)

    def search(self, query: NDArray[np.float32] | None = None) -> FakeQuery:
        """Start a query; passing a vector makes it a scoring search."""
        return FakeQuery(self._rows, query)


class FakeClipModel:
    """Stand-in for the CLIP bi-encoder that never loads a weight file.

    Records the keyword arguments of the most recent call so a test can assert
    the encoding contract the shared embedding space depends on.
    """

    def __init__(self) -> None:
        """Initialise with no recorded calls."""
        self.encode_calls: list[dict[str, object]] = []

    def encode(self, sentences: str, **kwargs: object) -> NDArray[np.float32]:
        """Return the fixed unit vector associated with ``sentences``.

        ``**kwargs`` is typed ``object`` rather than ``Any``: the recorded values
        are only ever compared, never called into, so the wider type costs
        nothing and keeps the file free of ``Any`` escape hatches.

        Args:
            sentences: The query string. Named to match the real
                ``SentenceTransformer.encode`` signature.
            **kwargs: Encoding options; recorded, not honoured.

        Returns:
            A ``(4,)`` float32 vector.
        """
        self.encode_calls.append({"sentences": sentences, **kwargs})
        vector = _QUERY_VECTORS.get(sentences, _DEFAULT_QUERY_VECTOR)
        return np.asarray(vector, dtype=np.float32)


@pytest.fixture
def image_rows() -> list[dict[str, Any]]:
    """Three rows spanning two splits, one with fewer than five captions.

    The caption counts differ on purpose: ``ImageDetail`` documents its captions
    as "usually five, not always", and a fixture where every row has exactly
    five would never exercise that.
    """
    return [
        {
            "id": DOG_ID,
            "file_name": f"{DOG_ID}.jpg",
            "split": "train",
            "captions": [
                "A black dog runs through shallow water .",
                "A dog splashes through a stream .",
                "A wet black dog running in water .",
                "A dog running through water outdoors .",
                "A black dog is playing in a creek .",
            ],
            "vector": np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
        },
        {
            "id": SLIDE_ID,
            "file_name": f"{SLIDE_ID}.jpg",
            "split": "train",
            "captions": [
                "Two children play on a red slide .",
                "Kids going down a playground slide .",
                "Children at a playground in the sun .",
                "A child slides down a red slide .",
            ],
            "vector": np.asarray([0.0, 1.0, 0.0, 0.0], dtype=np.float32),
        },
        {
            "id": CLIMB_ID,
            "file_name": f"{CLIMB_ID}.jpg",
            "split": "validation",
            "captions": [
                "A man climbs a steep rock face .",
                "A climber scales a cliff .",
                "A person climbing a large rock .",
                "A man in a harness on a rock wall .",
                "A rock climber reaching for a hold .",
            ],
            "vector": np.asarray([0.0, 0.0, 1.0, 0.0], dtype=np.float32),
        },
    ]


@pytest.fixture
def fake_table(image_rows: list[dict[str, Any]]) -> FakeTable:
    """The in-memory table the stubbed LanceDB connection hands back."""
    return FakeTable(image_rows)


@pytest.fixture
def fake_clip_model() -> FakeClipModel:
    """The encoder double, exposed so tests can inspect how it was called."""
    return FakeClipModel()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """An empty ``data/`` layout under ``tmp_path``.

    The lifespan and ``ImageRepository.open`` both refuse to start when these
    directories are absent, and that guard is worth keeping in the loop — so the
    directories are created, but stay empty. No dataset file is ever read: the
    JPEGs would only be touched by a request to ``/images/...``, which this suite
    does not make, and the table itself is served from memory.
    """
    (tmp_path / "images").mkdir()
    (tmp_path / "lancedb").mkdir()
    return tmp_path


@pytest.fixture
def client(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    fake_table: FakeTable,
    fake_clip_model: FakeClipModel,
) -> Iterator[TestClient]:
    """Yield a client for an app whose lifespan ran against the doubles.

    ``TestClient`` is entered as a context manager so the real lifespan executes
    — the resource bundle on ``app.state``, the dependency wiring and the
    shutdown path are all covered rather than bypassed with
    ``dependency_overrides``.

    ``get_settings`` is ``lru_cache``d, so its cache is cleared on both sides of
    the test: once so the patched ``FLICKR8K_DATA_DIR`` is picked up, and once
    afterwards so a cached test configuration cannot leak into another test or
    into an interpreter that later imports the app for real.
    """
    monkeypatch.setenv("FLICKR8K_DATA_DIR", str(data_dir))
    get_settings.cache_clear()

    connection = mocker.Mock(name="lancedb_connection")
    connection.table_names.return_value = ["images"]
    connection.open_table.return_value = fake_table
    mocker.patch("lancedb.connect", return_value=connection)
    mocker.patch("app.core.lifespan.SentenceTransformer", return_value=fake_clip_model)

    with TestClient(create_app()) as test_client:
        yield test_client

    get_settings.cache_clear()
