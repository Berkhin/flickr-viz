# Flickr8k Explorer

**A local, offline visualization and semantic-search tool for the Flickr8k image-captioning dataset.**

---

## Purpose

Flickr8k pairs ~8,000 photographs with five human-written captions each. It is a standard
benchmark for image captioning and vision-language grounding — but the usual way to inspect
it is a directory of JPEGs next to a text file, which makes it hard to answer the questions
CV researchers actually care about:

- What does the caption distribution look like? Where is the vocabulary thin?
- Are there systematic annotation biases, near-duplicate images, or degenerate captions?
- Which images are semantically close to a given concept — *"a dog running through water"* —
  without relying on keyword matching?
- Where does a vision-language model's notion of similarity disagree with the human captions?

This tool provides a fast browsing UI, per-image caption inspection, dataset-level
statistics, and **CLIP-powered semantic search** (text→image and image→image), all running
entirely on a local machine.

> **Status:** early scaffolding. Setup and run instructions are placeholders — see below.

---

## Key Features

- **Gallery browsing** — paginated, thumbnail-backed grid over the full corpus.
- **Image detail view** — the image alongside all of its reference captions.
- **Semantic search** — natural-language queries resolved through a shared CLIP embedding
  space; no keyword index, no exact-match requirement.
- **Similar-image search** — use any dataset image as the query vector.
- **Dataset statistics** — caption-length distributions, vocabulary and token frequencies,
  per-split counts.

---

## Architecture Overview

The system splits into a **one-time offline pipeline** and a **read-only serving path**.
This split is deliberate: CLIP inference on an Intel CPU is far too slow to sit inside a
request handler, so all embedding work happens ahead of time.

### Offline pipeline (run once, via `scripts/`)

```
Hugging Face `datasets`          ┌─────────────────────────────┐
  └── Flickr8k images + captions │  1. Ingest & normalize      │
                                 │     captions, build manifest│
                                 │  2. Generate thumbnails     │
                                 │  3. Encode images with      │
                                 │     CLIP (clip-ViT-B-32)    │
                                 │     → 512-d vectors         │
                                 │  4. Write vectors + metadata│
                                 │     into LanceDB, build ANN │
                                 └──────────────┬──────────────┘
                                                ▼
                                        data/lancedb/  (on-disk)
```

### Serving path

```
┌───────────────────────────┐        ┌────────────────────────────────────┐
│  React 19 + Vite + TS     │  HTTP  │  FastAPI (Uvicorn)                 │
│  Tailwind + Shadcn UI     │ ─────► │                                    │
│  TanStack Query           │  JSON  │  routes → services → repositories  │
└───────────────────────────┘ ◄───── │                                    │
                                     │  • CLIP text encoder (in-memory,   │
                                     │    loaded once at startup)         │
                                     │  • LanceDB connection (embedded)   │
                                     └───────────────┬────────────────────┘
                                                     ▼
                                       data/lancedb/ ── data/raw (images)
```

**Why this shape:**

- **LanceDB, embedded.** A file-backed, zero-service vector store. No Docker, no daemon,
  no network port, no external dependency — it is a directory under `data/`. Columnar
  storage means image metadata and captions live alongside the vectors, so a single ANN
  query returns everything needed to render a result card.
- **CLIP `clip-ViT-B-32` via `sentence-transformers`.** Images and text are projected into
  the same 512-dimensional space, so a text query can be compared directly against image
  vectors by cosine similarity. Images are encoded offline; only the short query string is
  encoded at request time (fast enough on CPU).
- **Layered backend.** HTTP handling, business logic, and data access are strictly
  separated, which keeps the search logic testable without spinning up a server.

Full engineering rules and rationale live in [`CLAUDE.md`](./CLAUDE.md).

---

## Tech Stack

### Backend
| Component | Choice |
|---|---|
| Language | Python 3.12+ |
| Framework | FastAPI |
| Validation / config | Pydantic v2, pydantic-settings |
| Server | Uvicorn |
| Lint / format | Ruff |
| Type checking | mypy (strict) |
| Testing | pytest |

### Data & ML (all local, CPU-only)
| Component | Choice |
|---|---|
| Dataset access | Hugging Face `datasets` (Flickr8k) |
| Embeddings | `sentence-transformers` — `clip-ViT-B-32` (512-d) |
| Vector store | `lancedb` (embedded, on-disk) |
| Tensor runtime | `torch` (CPU build) |
| Image I/O | Pillow |

### Frontend
| Component | Choice |
|---|---|
| Framework | React 19 |
| Build tool | Vite |
| Language | TypeScript (`strict`) |
| Styling | Tailwind CSS |
| Components | Shadcn UI |
| Server state | TanStack Query |
| Lint / format | ESLint + Prettier |

---

## Constraints

This project runs **entirely on a local machine**:

- **No cloud services.** No hosted inference, managed databases, or object storage.
- **No external vector database.** LanceDB is embedded, not a server.
- **No paid APIs.** All model inference is local.
- **Target hardware: macOS on Intel CPU.** No CUDA, no MPS — CPU-only `torch`.
- **Network is used once**, during initial ingestion, to download the Flickr8k dataset and
  CLIP weights. After that the application runs fully offline.

---

## Project Structure

```
flickr-viz/
├── backend/
│   ├── app/
│   │   ├── api/routes/     # HTTP layer: routing, validation, status codes
│   │   ├── core/           # settings, logging, app lifespan
│   │   ├── models/         # Pydantic schemas
│   │   ├── services/       # business logic (framework-agnostic)
│   │   └── repositories/   # LanceDB / filesystem access
│   └── tests/
├── frontend/
│   └── src/
│       ├── components/ui/  # Shadcn primitives
│       ├── features/       # vertical slices: gallery, search, stats
│       ├── hooks/          # data-fetching and UI hooks
│       ├── lib/            # API client, utilities
│       └── types/          # shared types
├── data/                   # git-ignored
│   ├── raw/                # dataset cache + images
│   ├── processed/          # captions, manifests, thumbnails
│   └── lancedb/            # vector index
├── docs/                   # design notes, decisions
└── scripts/
    ├── bootstrap.sh        # (re)create the directory skeleton — idempotent
    └── ...                 # offline ingestion / embedding / indexing CLIs
```

---

## Setup Instructions

> ⚠️ **Placeholder — to be completed.**
>
> Will cover:
> - Prerequisites (Python 3.12+, Node.js LTS, available disk space for the dataset and index)
> - Backend virtual environment and dependency installation (CPU-only `torch` wheels)
> - Frontend dependency installation and Shadcn UI initialization
> - Environment configuration (`.env` from `.env.example`)
> - One-time data pipeline: dataset download → thumbnail generation → CLIP embedding →
>   LanceDB index build, with expected runtime on an Intel CPU

```bash
# TODO
```

---

## How to Run

> ⚠️ **Placeholder — to be completed.**
>
> Will cover:
> - Starting the FastAPI backend (Uvicorn, dev vs. production mode)
> - Starting the Vite frontend dev server
> - Default ports and the local URL to open
> - API documentation endpoint (`/docs`)
> - Running the test suite, linters, and type checkers

```bash
# TODO
```

---

## Documentation

- [`CLAUDE.md`](./CLAUDE.md) — project rules, architecture contract, and coding standards
- [`docs/api.md`](./docs/api.md) — backend endpoint contract and serving-layer decisions
- [`docs/frontend.md`](./docs/frontend.md) — React client structure, decisions, and verification status
- [`docs/`](./docs/) — design notes and architectural decisions

---

## License & Data

Flickr8k is distributed by its original authors under its own terms; this repository
contains **no dataset images or captions**. All data is downloaded locally by the user
during setup and is git-ignored.
