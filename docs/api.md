# Backend API — contract and design decisions

Recorded per CLAUDE.md §7. Covers the serving layer only; the offline pipeline is
documented in `scripts/ingest.py`.

## Running

```bash
uvicorn app.main:app --app-dir backend --reload   # http://localhost:8000
```

Interactive schema at `/docs`, raw OpenAPI at `/openapi.json`.

The process refuses to start if `data/images/` or the LanceDB table is missing, with a
message naming `scripts/ingest.py`. The API is a pure reader of what that script
produces (CLAUDE.md §4.2) and never writes to the index.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/dataset/stats` | Total image count and per-split breakdown |
| `GET` | `/api/dataset?offset=&limit=` | Paginated summaries (`limit` ≤ 200, default 50) |
| `GET` | `/api/dataset/{id}` | One image with all reference captions; `404` if absent |
| `POST` | `/api/search` | Text→image CLIP search; body `{"query": str, "limit": int}` |
| `GET` | `/images/{file_name}` | Original JPEGs, served by `StaticFiles` |

Every image object carries a root-relative `image_url` (e.g. `/images/123_abc.jpg`), so
the client never composes paths itself. Relative rather than absolute so the same
response is valid whether the browser reaches the API directly or through the Vite proxy.

## Decisions

**Layering.** `api/routes → services → repositories → LanceDB`, per CLAUDE.md §4.1.
`repositories/image_repository.py` is the only module importing `lancedb`; services import
no web framework and are testable without an HTTP client. The initial task spec proposed a
flat `main.py` / `schemas.py` / `api.py`; the layered structure was chosen instead after
raising the conflict.

**Singletons live in the lifespan.** `app/core/lifespan.py` loads the CLIP bi-encoder and
opens the table once and hangs a frozen `AppResources` dataclass off `app.state`. Loading
the model costs ~5 s of CPU here — per-request loading is not an option, and import-time
loading would make the module unimportable without a populated `data/`. A typed container
on one well-known attribute keeps the otherwise-untyped `app.state` checkable by mypy.

**Blocking work is offloaded.** LanceDB's client is synchronous and torch inference is
CPU-bound. Routes are `async`, and services push both onto anyio's worker-thread pool, so
a scan or an encode cannot stall the event loop.

**Query encoding is the one runtime inference.** CLAUDE.md §2 permits it: a short string is
a ~tens-of-milliseconds forward pass, against ~15 minutes for the 8k-image corpus.
`normalize_embeddings=True` is passed explicitly — it is *not* the sentence-transformers
default, it matches what ingestion applied to the image side, and cosine ranking is only
meaningful when both sides are unit length. `encode()` is used rather than 5.x's
`encode_query()`, which would apply a retrieval prompt template CLIP has no notion of.

**Distance vs. score.** LanceDB returns `_distance`; with the cosine metric on unit vectors
that is exactly `1 - cosine_similarity`. The repository inverts it so nothing above that
layer knows the store reports a distance. Note that CLIP's modality gap makes absolute
text↔image similarities low (~0.2–0.35 for good matches) — rank order is the signal, not
the magnitude.

**No ANN index.** Consistent with the closing note in `scripts/ingest.py`: at ~8k rows a
brute-force scan over 8k × 512 float32 is single-digit milliseconds and exact, while
IVF_PQ's defaults would quantize vectors for no latency win. Searches return exact nearest
neighbours.

**Pagination ordering** is the table's scan order — the order ingestion wrote rows in
(train, then validation, then test), verified stable across repeated calls. This is a
property of a static, never-compacted, read-only table rather than a sort guarantee from
LanceDB; an explicit sort key would be required if the index ever became writable at
runtime.

**Search is `POST`.** The query is body-shaped input that will grow options (split filter,
image→image), and a `GET` would invite caching of results that depend on the index rather
than on the URL alone.

**Input hardening.** Image ids are constrained to `^[A-Za-z0-9._-]+$` at the route (a
malformed id is a `422`, never reaching the store), and the repository additionally escapes
single quotes before embedding an id in a filter expression — defence in depth for the one
place a caller-supplied string reaches a query expression.

**CORS** allows `http://localhost:5173` and `http://127.0.0.1:5173` with credentials off —
the API has no auth and sets no cookies. Methods and headers are enumerated rather than
wildcarded.

## Dependency note

`fastapi` is installed plain, deliberately **not** `fastapi[standard]`: that extra pulls in
`fastapi-cloud-cli`, which CLAUDE.md §2 rules out. `uvicorn` is likewise unextra'd —
`uvicorn[standard]`'s uvloop/httptools buy nothing measurable for a single-user localhost
tool, and both ship native code that would need macOS x86_64 wheels.

## Verification status

All endpoints exercised against the live server with the current 25-row smoke-test index
(`scripts/ingest.py --limit 25`): stats, first/tail pagination pages, detail, `404` on an
unknown id, `422` on a malformed id, static image delivery, path-traversal rejection, CORS
preflight (allowed and refused origins), search-payload bounds, and two semantic queries
returning sensible cross-modal rankings. `ruff check` and `mypy --strict` both pass.

Since then the manual pass has been backed by an automated one: `backend/tests/test_api.py`
(30 cases, ~0.5 s) drives the same contract through `TestClient`, with only `lancedb.connect`
and the `SentenceTransformer` constructor stubbed — the lifespan, dependency wiring,
services, repository row mapping and Pydantic serialization all run for real. Fixtures and
the in-memory LanceDB double live in `backend/tests/conftest.py`.

**Not yet covered:** the repository is tested only against that hand-written double, so no
automated check would notice if lancedb's real query-builder semantics drifted from what it
models (vector dimensionality, filter parsing and scan ordering are all approximated).
Path-traversal rejection and CORS preflight remain manually verified — both are handled by
middleware and static-file mounting that `TestClient` does not exercise the same way. There
is no suite below the API boundary; the empty `backend/tests/{unit,integration}/` scaffold
directories have been removed rather than left standing in for one.
