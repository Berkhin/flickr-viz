# Backend API — contract and design decisions

Recorded per CLAUDE.md §7. Covers the serving layer only; the offline pipeline is
documented in `scripts/ingest.py` and `scripts/project.py`.

## Running

```bash
uvicorn app.main:app --app-dir backend --reload   # http://localhost:8000
```

Interactive schema at `/docs`, raw OpenAPI at `/openapi.json`.

The process refuses to start if `data/images/` or the LanceDB table is missing, with a
message naming `scripts/ingest.py`. The API is a pure reader of what that script
produces (CLAUDE.md §4.2) and never writes to the index.

`data/projection.json` and `data/analysis.json` are treated differently on purpose: both
are **optional**. If it is
absent or unparseable the process starts normally, `/api/dataset/stats` reports
`projection_available: false`, and `/api/projection` answers `404` with a message naming
`scripts/project.py`; `analysis_available` reports the other, and the quality filters
resolve to nothing without it. A missing optional capability should degrade one feature,
not the application.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/dataset/stats` | Total image count and per-split breakdown |
| `GET` | `/api/dataset?offset=&limit=` | Paginated summaries (`limit` ≤ 200, default 50) |
| `GET` | `/api/dataset/{id}` | One image: `{image, analysis}`; `404` if absent |
| `POST` | `/api/search` | CLIP search by text or by example; body carries exactly one of `query` / `image_id` |
| `GET` | `/api/projection` | Every image's 2-D position and filter-match flag; `404` if not computed |
| `POST` | `/api/export` | CSV/JSONL manifest; body `{"format", "ids", "query", "limit", "splits", "caption_contains"}` |
| `GET` | `/images/{file_name}` | Original JPEGs, served by `StaticFiles` |

Every image object carries a root-relative `image_url` (e.g. `/images/123_abc.jpg`), so
the client never composes paths itself. Relative rather than absolute so the same
response is valid whether the browser reaches the API directly or through the Vite proxy.

### Filtering

`GET /api/dataset` and `GET /api/projection` take `split` (repeatable), `caption_contains`
and `quality_flag`; `POST /api/search` and `POST /api/export` take the same three as
`splits`, `caption_contains` and `quality_flag` in the body. All four resolve to one `ImageFilter` domain
object, and only `app/repositories/filters.py` turns it into SQL.

Three properties are worth stating because each fails silently rather than loudly:

- **Search pre-filters.** `where(expr, prefilter=True)` narrows the candidate set *before*
  the k-NN scan. With a post-filter, `limit=20` inside one split would return the
  survivors of the global top 20 — fewer than 20 results, with no error.
- **`%` and `_` in a caption filter are literal.** They are escaped and the predicate
  declares `ESCAPE '\'`. Verified against the real table: unescaped, `%` matches all
  8 000 rows.
- **A filtered page reports two totals.** `total` counts matches and drives pagination;
  `corpus_total` is the unfiltered size, so the UI can say "2 014 of 8 000".
- **A quality flag is not a predicate on a row.** It comes from an offline artefact, so it
  is resolved to an id set once, at the route boundary, and compiled into an ordinary
  `id IN (…)`. That is what lets it intersect the other two filters, paginate, and reach
  export without any of those paths knowing it exists. Requested with no analysis loaded,
  it resolves to the *empty* set and compiles to `false` — unsatisfiable, not ignored.

### `GET /api/dataset/{id}`

The response is **nested**: `{"image": {…captions…}, "analysis": {…} | null}` rather than
the record at the top level. The two halves come from different places — captions from the
index, measurements from an optional artefact — and nesting keeps "no analysis has been
computed" expressible as `null` instead of as a record with zeroed fields.

`analysis` carries the image's nearest neighbour, the cosine to it, and `caption_rank`:
the median position of this image when each of its own captions is used as a query.
`caption_rank` is itself nullable, because `scripts/analyze.py --no-captions` produces
everything else without it.

### Search by example

`POST /api/search` accepts `image_id` in place of `query`, and a `model_validator` rejects
a body carrying both or neither. This is the cheapest thing the API does: the image's
embedding was computed during ingestion, so there is **no inference at all** — a keyed read
and the same brute-force scan a text search ends with. The query image is dropped from its
own results, and one extra candidate is requested so the caller still gets the count it
asked for.

### `GET /api/projection`

Returns the whole cloud in one response, unpaged. A scatter plot missing a page is not a
smaller plot, it is a wrong one. On the full corpus that is ~695 KB of JSON, which
`GZipMiddleware` compresses to ~174 KB — one request, cached for the session.

Points that fall *outside* the filter are still returned, flagged `matches: false`, so the
client can dim rather than drop them. Where a subset sits relative to the rest of the
corpus is the question the view exists to answer.

The payload deliberately carries no `image_url` and no captions: at 8 000 points those
fields would add most of a megabyte of near-duplicate strings. The client fetches the full
record from `/api/dataset/{id}` when the user hovers a point, which reuses the cache entry
the inspector already fills.

`explained_variance_ratio` is `null` for t-SNE rather than zero — for t-SNE the quantity
is undefined, and a zero would read as "explains nothing".

### `POST /api/export`

`POST` rather than `GET` because a region selected on the map is potentially thousands of
ids, which no URL should carry. Three sources, in precedence order: an explicit `ids` list,
then `query` (re-ranked server-side, so the file corresponds to a reproducible query rather
than to whatever the client had loaded), then everything matching the filter.

The filter is **not** re-applied to an explicit `ids` list: the user selected those exact
images, and dropping some because a filter moved underneath would be a surprise.

The response is a `StreamingResponse` generated lazily and paged out of the store 500 rows
at a time, so a whole-corpus export never materialises 8 000 records at once.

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

All endpoints exercised against the live server on the **full 8 000-image index**: stats,
first/tail pagination pages, detail, `404` on an unknown id, `422` on a malformed id, static
image delivery, path-traversal rejection, CORS preflight (allowed and refused origins),
search-payload bounds, and two semantic queries returning sensible cross-modal rankings.

The filtering, projection and export paths were verified the same way, against the real
store rather than the double:

| Check | Result |
|---|---|
| `count_rows(filter=…)` for `split = 'test'` | 1 000 of 8 000 |
| `caption_contains=dog` | 2 014 rows; with `split=train`, 242 |
| `caption_contains=%` (literal) | 0 rows — escaping holds |
| `split=TEST` (malformed) | `422` |
| Filtered k-NN, `limit=5`, `splits=["test"]` | 5 hits, all in `test` — pre-filter confirmed |
| `GET /api/projection` | 695 KB raw, 174 KB gzipped, 0.28 s |
| `GET /api/projection?split=test` | `count` 8 000, `match_count` 1 000 |
| Export of the `train`+`dog` slice | 1 528 rows in 0.37 s, `score` column empty |
| Ranked export | scores present and descending; coordinates populated |
| `analyze.py --no-captions` on the full corpus | 52 pairs above 0.95, **22 crossing a split**, ~4 s |
| Full `analyze.py` | R@1 29.82%, R@5 53.29%, R@10 63.28% over 40 000 captions, ~9 min |
| `quality_flag=near-duplicate` / `cross-split-duplicate` / `weak-captions` | 63 / 32 / 200 images |
| `quality_flag=cross-split-duplicate&split=test` | 10 images — the flag intersects the split filter |
| `POST /search` with `image_id` of the duplicated kayak photo | its byte-identical twin first, cosine 1.0 |

`ruff check`, `ruff format --check` and `mypy --strict` all pass.

The manual pass is backed by an automated one: `backend/tests/test_api.py`
(97 cases, ~2 s) drives the same contract through `TestClient`, with only `lancedb.connect`
and the `SentenceTransformer` constructor stubbed — the lifespan, dependency wiring,
services, repository row mapping and Pydantic serialization all run for real. Fixtures and
the in-memory LanceDB double live in `backend/tests/conftest.py`.

That double **evaluates** filter predicates instead of recording them, and raises on any
clause shape it does not recognise. Without that, every filtering test would pass whether
or not the filter did anything.

**Not yet covered:** the repository is tested only against that hand-written double, so no
automated check would notice if lancedb's real query-builder semantics drifted from what it
models (vector dimensionality, filter parsing and scan ordering are all approximated).
Path-traversal rejection and CORS preflight remain manually verified — both are handled by
middleware and static-file mounting that `TestClient` does not exercise the same way. There
is no suite below the API boundary.
