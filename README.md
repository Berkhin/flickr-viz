# Flickr8k Explorer

**A local, offline visualization and semantic-search tool for the Flickr8k image-captioning
dataset — CLIP retrieval, caption inspection, and corpus statistics, running entirely on
one machine.**

---

## Why this exists

Flickr8k pairs ~8,000 photographs with five human-written captions each. It is a standard
benchmark for image captioning and vision–language grounding, but it ships as a directory
of JPEGs beside a text file — which makes the questions a CV researcher actually asks
about a corpus tedious to answer:

- *Which images does a vision–language model consider close to "a dog running through
  shallow water"?* — a question keyword search over captions cannot answer, because the
  captions may never use those words.
- *What do the reference captions for this particular image look like side by side?* —
  annotation disagreement and degenerate captions are visible instantly in a grid, and
  invisible in a text file.
- *Where does CLIP's notion of similarity diverge from the human annotation?* — the tool
  surfaces the ranked similarity next to the captions, so the two can be compared directly.

The tool is a browsing and probing surface for exactly that: paginated gallery, per-image
caption inspection, corpus counts, and natural-language semantic search over a pre-built
CLIP index — with no cloud service, no external database, and no network access after the
one-time ingestion step.

### What it does today

| Capability | Detail |
|---|---|
| **Gallery browsing** | Paginated grid over the full corpus, incremental "Load more" |
| **Image inspector** | Full-size image with all of its reference captions |
| **Semantic search** | Free-text query → CLIP-ranked images, with similarity scores |
| **Corpus statistics** | Total image count and per-split (train/val/test) breakdown |

See [Scope and honest status](#scope-and-honest-status) for what is deliberately *not*
built.

---

## Architecture

The system splits into a **one-time offline pipeline** and a **read-only serving path**.
That split is the central design decision: CLIP inference on an Intel CPU runs at roughly
10 images/s, so embedding the corpus takes ~15 minutes — far too slow to live inside a
request handler. All image embedding happens ahead of time; the API only ever *queries*
what the pipeline produced.

```
  ONE-TIME, OFFLINE                              SERVING (read-only)
  ┌───────────────────────────┐                  ┌────────────────────────────┐
  │ scripts/ingest.py         │                  │ React 19 + Vite + TS       │
  │                           │                  │ Tailwind v4 + Shadcn UI    │
  │  HF datasets              │                  │ TanStack Query             │
  │   └ jxie/flickr8k         │                  └─────────────┬──────────────┘
  │  → write JPEGs            │                       HTTP / JSON, :5173→:8000
  │  → CLIP ViT-B/32 encode   │                  ┌─────────────▼──────────────┐
  │    (CPU, 512-d, batched)  │                  │ FastAPI (Uvicorn, :8000)   │
  │  → write vectors+captions │                  │ routes → services → repos  │
  └────────────┬──────────────┘                  │  • CLIP text encoder,      │
               │                                 │    loaded once at startup  │
               ▼                                 │  • LanceDB handle, opened  │
     data/images/  data/lancedb/ ◄───────────────┤    once at startup         │
     (JPEGs)       (vectors + metadata)          └────────────────────────────┘
```

**Only the user's query string is embedded at request time** — a single short forward pass,
tens of milliseconds on CPU. Text and images land in the same 512-dimensional CLIP space,
so a text query is ranked against image vectors by cosine similarity directly.

### Tech stack

| Layer | Choice | Rationale |
|---|---|---|
| **Backend** | Python 3.12, FastAPI, Pydantic v2, Uvicorn | Async I/O, typed request/response models, OpenAPI for free at `/docs` |
| **Inference** | `sentence-transformers` `clip-ViT-B-32`, CPU-only `torch` | Shared 512-d image/text embedding space; runs locally with no paid API and no GPU |
| **Vector store** | **LanceDB**, embedded | Zero-setup: it is a *directory*, not a service. No Docker, no daemon, no port. Its columnar Lance format keeps captions and metadata in the same table as the vectors, so one query returns everything a result card needs |
| **Frontend** | React 19, TypeScript (strict), Vite, Tailwind CSS v4, Shadcn UI, TanStack Query | Server state (caching, pagination, retries) owned by the query layer; components stay render-only |
| **Quality** | Ruff, mypy `--strict`, ESLint, Prettier, `tsc -b` | Enforced across `backend/` and `scripts/` |

The full engineering contract — layering rules, coding standards, and the constraints that
shaped these choices — is in [`CLAUDE.md`](./CLAUDE.md).

---

## Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.12** | **Exactly 3.12.** `torch`'s last macOS x86_64 wheel is 2.2.2, which supports cp38–cp312 only — 3.13+ cannot install torch on an Intel Mac. |
| **Node.js 20+** | Verified on Node 24.18. `npm` ships with it. |
| **~4 GB free disk** | ≈1 GB Hugging Face download cache, ≈1 GB prepared dataset in `data/raw/`, ≈1 GB extracted JPEGs in `data/images/`, ≈580 MB CLIP weights, plus the LanceDB table. |
| **Network, once** | Only during ingestion, to pull the dataset and CLIP weights. Everything afterwards runs fully offline. |
| **[`uv`](https://docs.astral.sh/uv/)** *(optional)* | Recommended for a fast, reproducible install. A plain `venv` + `pip` path is given below. |

Target hardware is **macOS on Intel CPU**. There is no CUDA or MPS code path anywhere in
this project; `torch_device` is pinned to `"cpu"` as a validated literal.

---

## Setup

All commands are run from the repository root.

### 1. Python environment

With `uv` (recommended):

```bash
uv venv backend/.venv --python 3.12
uv pip install --python backend/.venv/bin/python -r requirements.txt
uv pip install --python backend/.venv/bin/python -r requirements-dev.txt   # optional: ruff, mypy, pytest
source backend/.venv/bin/activate
```

Or with the stdlib tooling:

```bash
python3.12 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt   # optional
```

CPU wheels are the default on macOS — no `--index-url` is needed. Every version in
`requirements.txt` is pinned, with the hardware ceiling that forced each pin documented
in the file itself.

### 2. Build the index (one-time)

This downloads Flickr8k and the CLIP weights, writes the JPEGs to `data/images/`, encodes
every image on the CPU, and stores the 512-d vectors with their captions in LanceDB.

```bash
# Fast smoke test — 100 images, ~10 s of embedding. Start here.
python scripts/ingest.py --limit 100

# Full corpus — ~8k images, ~15 minutes of embedding on an Intel CPU.
python scripts/ingest.py
```

The script is **idempotent and resumable**: rows already in the table are skipped, so an
interrupted run can simply be restarted. `--limit N` always takes a stable prefix, so a
limited run and a full run agree on record *i* — meaning you can smoke-test with `--limit`
and later run the full ingest without `--force`.

Useful flags: `--force` (drop and rebuild), `--batch-size N` (images per forward pass),
`--threads N` (cap torch's CPU threads), `--verbose`. Run `python scripts/ingest.py --help`
for the full list.

> Those timings are embedding time. The **first** run also downloads ~1 GB of dataset and
> ~580 MB of CLIP weights, which dominates it; both are cached, so every later run —
> including the full ingest after a `--limit` smoke test — skips straight to encoding.

### 3. Start the backend

```bash
source backend/.venv/bin/activate          # if not already active
uvicorn app.main:app --app-dir backend --reload
```

- API: <http://localhost:8000>
- Interactive OpenAPI docs: <http://localhost:8000/docs>

The process **refuses to start** if `data/images/` or the LanceDB table is missing, with an
error naming `scripts/ingest.py`. That is intentional: a server that serves empty pages is
harder to diagnose than one that will not boot.

### 4. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>.

The port is pinned with `strictPort` because the backend's CORS policy whitelists exactly
`localhost:5173` and `127.0.0.1:5173`; a silent fallback to 5174 would surface as an opaque
CORS failure. If you need to run the API elsewhere, copy `frontend/.env.example` to
`frontend/.env`, set `VITE_API_BASE_URL`, and add the new Vite origin to
`FLICKR8K_CORS_ALLOW_ORIGINS` on the backend.

### Configuration

Backend settings are environment-driven via `pydantic-settings`, read from the process
environment or a repository-root `.env`, each prefixed `FLICKR8K_` (see
`backend/app/core/config.py`). Every path, port, model id, and bound has a documented
default — **no configuration is required to run**.

---

## API surface

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/dataset/stats` | Total image count and per-split breakdown |
| `GET` | `/api/dataset?offset=&limit=` | Paginated image summaries (`limit` ≤ 200, default 50) |
| `GET` | `/api/dataset/{id}` | One image with all reference captions; `404` if absent |
| `POST` | `/api/search` | Text→image CLIP search; body `{"query": str, "limit": int}` |
| `GET` | `/images/{file_name}` | Original JPEGs, served by `StaticFiles` |

Contract details and the reasoning behind each decision: [`docs/api.md`](./docs/api.md).
Frontend structure and decisions: [`docs/frontend.md`](./docs/frontend.md).

---

## Development commands

```bash
# Backend (from the repo root, venv active)
ruff check . && ruff format --check .
mypy                     # strict mode; config in pyproject.toml
pytest                   # 30 API contract tests; ~0.5 s, no dataset required

# Frontend (from frontend/)
npm run typecheck        # tsc -b
npm run lint             # ESLint flat config
npm run format:check     # Prettier
npm run build            # tsc -b && vite build
```

---

## Design decisions

**Modularity — a one-directional dependency chain.** The backend is layered
`api/routes → services → repositories → LanceDB`, and the direction is enforced by what
each layer is allowed to import. Routes handle HTTP only: parse, call exactly one service,
map to a response model, pick a status code. Services hold the business logic and import no
web framework at all — which is what makes ranking and statistics testable without an HTTP
client. `repositories/image_repository.py` is the *only* module in the codebase that
imports `lancedb`, so swapping the store would touch one file. The frontend mirrors this:
vertical feature slices (`features/gallery`, `features/search`, `features/stats`,
`features/inspector`), data fetching confined to hooks, components that only render.

**Expensive resources are owned by the application lifespan.** The CLIP bi-encoder (~5 s to
load) and the LanceDB handle are created once at startup and hung off `app.state` in a
frozen, typed dataclass, then injected into routes with `Depends`. No module-level
singletons, no per-request model loading, and `app.state` stays checkable by mypy.

**Blocking work is offloaded.** LanceDB's client is synchronous and torch inference is
CPU-bound. Routes are `async` and services push both onto the worker-thread pool, so a
table scan or a query encode cannot stall the event loop.

**LanceDB over a vector-DB server.** For a single-user local tool, a Pinecone/Weaviate/
Qdrant deployment is infrastructure with no payoff. LanceDB is embedded and file-backed —
`data/lancedb/` is a directory — so the reviewer runs two commands, not a container stack.
Because its columnar format stores captions and metadata alongside the vectors, one query
returns a fully renderable result; there is no second lookup to join metadata back on.

**No ANN index, deliberately.** At ~8k rows, a brute-force scan over 8k × 512 float32 takes
single-digit milliseconds and is *exact*. Building an IVF_PQ index would quantize the
vectors — trading recall for a latency win that does not exist at this scale. This is a
scale-appropriate choice, not an omission.

**Correctness in the embedding space.** `normalize_embeddings=True` is passed explicitly on
both the ingestion and the query side. It is *not* the `sentence-transformers` default, and
cosine ranking is only meaningful when both sides are unit length — a silent mismatch here
degrades search into noise rather than failing loudly. Similarly, the query encoder is
pinned to the same checkpoint the images were embedded with, because a mismatch produces a
"shared" space that isn't shared.

**Usability for the researcher.** The interface is built around the thing a researcher
does repeatedly: type a concept, look at what came back, open a result, read the human
captions against the model's similarity score. Search results carry their similarity
inline, and the inspector is reachable from both the gallery and a search hit, so the
model's judgement and the human annotation are always one click from each other. Note that
CLIP's modality gap keeps absolute text↔image scores low (~0.2–0.35 even for good matches)
— **rank order is the signal, not the magnitude**; the UI presents scores accordingly.

**Hardening at the edge.** Image ids are constrained to `^[A-Za-z0-9._-]+$` at the route, so
a crafted id becomes a `422` and never reaches a filter expression or a filesystem path;
the repository escapes quotes as a second layer. CORS enumerates its methods and headers
rather than wildcarding, with credentials off.

---

## Scope and honest status

**Automated:** 30 pytest cases in `backend/tests/test_api.py` cover the HTTP contract —
stats, pagination windows and bounds, caption retrieval, `404`/`422` handling, search
ranking, payload validation, and the `normalize_embeddings` invariant that silently skews
every ranking if it is ever dropped. They drive the real lifespan, wiring, services,
repository mapping and serialization; only the LanceDB connection and the CLIP encoder are
replaced by in-memory doubles, so the suite needs no dataset and finishes in about half a
second. `ruff check`, `ruff format --check`, `mypy --strict`, `npm run lint`,
`npm run typecheck` and `npm run build` all pass.

**Manual**, per [`docs/api.md`](./docs/api.md) and [`docs/frontend.md`](./docs/frontend.md):
endpoints were exercised against a live server on a real index (including path-traversal
rejection and CORS preflight, which sit in middleware the test client bypasses), and the UI
was driven in headless Chrome.

**Not built, and knowingly so:**

- **No test coverage below the API boundary or in the browser.** The repository is exercised
  only through an in-memory double, so nothing automated asserts that our assumptions about
  LanceDB's real query builder still hold; there is no frontend test suite (no Vitest, no
  e2e) at all. Those are the next two gaps I would close.
- **Image→image search** is designed for (search is a `POST` with a body precisely so the
  request can grow a query-image field) but not implemented.
- **Caption-level statistics** — length distributions, vocabulary, token frequencies — are
  not implemented. Statistics today are corpus counts and the per-split breakdown.
- **No filtering.** `split` is stored, returned and shown on every card, but neither the
  gallery nor search can be narrowed to one split.
- **No URL state**, and browse navigation is "Load more" only — no offset jump and no
  virtualisation. A query or an image is therefore not bookmarkable or shareable, and
  reaching the tail of the corpus takes many clicks.
- **Responsive layout below `sm`** is unverified; the app has been viewed at desktop widths.

---

## License and data

Flickr8k is distributed by its original authors under their own terms. **This repository
contains no dataset images or captions** — everything is downloaded locally during
ingestion and is git-ignored, along with the model weights and the LanceDB directory.
