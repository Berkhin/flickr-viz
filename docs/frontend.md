# Frontend — contract and design decisions

Recorded per CLAUDE.md §7. Covers the React client only; the API contract is in
[`api.md`](./api.md) and the offline pipeline in `scripts/ingest.py`.

## Running

```bash
npm --prefix frontend install
npm --prefix frontend run dev          # http://localhost:5173
```

The backend must already be serving on `http://localhost:8000` — the client is a pure
consumer of the API and has no fixtures or mock mode.

| Script | Purpose |
|---|---|
| `npm run dev` | Vite dev server on a pinned port 5173 |
| `npm run build` | `tsc -b` then a production bundle into `dist/` |
| `npm run typecheck` | `tsc -b` alone |
| `npm run lint` | ESLint (flat config) |
| `npm run format` / `format:check` | Prettier |

## Structure

```
src/
├── App.tsx                  # shell: header (search) / main / footer (stats)
├── main.tsx                 # QueryClient + providers
├── components/ui/           # shadcn primitives — vendored, not hand-edited
├── components/StatusPanel.tsx
├── features/
│   ├── gallery/             # browse grid, cards, pagination hook, view model
│   ├── search/              # search bar, ranked results, search hook
│   ├── inspector/           # detail dialog + detail hook
│   └── stats/               # footer counts
├── lib/                     # api-client, query-keys, cn()
├── styles/tailwind.css      # Tailwind v4 CSS-first entry
└── types/                   # wire-format mirrors of the Pydantic DTOs
```

Every feature slice owns its own hooks, so the scaffold's `src/hooks/` and `src/pages/`
never acquired a file and have been removed (CLAUDE.md §7: no speculative structure).
Components render, hooks fetch (CLAUDE.md §4.3).

## Decisions

**Server state is TanStack Query; client state is two `useState` calls.** `App` owns only
the submitted query and the selected image. The task brief asked for hooks or a light fetch
wrapper and warned off Redux-style stores; TanStack Query is a server-cache rather than a
global store, and CLAUDE.md §3 mandates it, so the conflict was raised and resolved in its
favour. Search progress reaches the header through `useIsFetching` rather than by lifting the
query out of its view.

**`staleTime: Infinity`.** The index is built offline and the API only reads it, so no
response can change while the app is open. Refetching would be pure waste — most sharply for
search, where a cache miss costs a CPU forward pass through CLIP's text encoder. Retries are
suppressed for any status below 500: a 404 or a 422 is a verdict, not a hiccup.

**Search hits seed the detail cache.** `SearchResultResponse.image` is a full
`ImageDetailResponse`, captions included, so opening the inspector on a search result passes
that record to `useImageDetail` as `initialData` and renders with no second request. Opening
the same image later from the browse grid is then served from the same cache entry. A grid
item carries no captions and does fetch.

**One grid, two sources.** Browse returns summaries; search returns ranked details. Both are
normalised into a `GalleryItem` view model in `features/gallery/gallery-item.ts`, so the grid
and card components never branch on where a row came from.

**Image URLs are resolved, not composed.** The API returns `image_url` root-relative on
purpose (see `api.md`); the client only prefixes the API origin. Composing `/images/` +
`file_name` in the client would duplicate a decision that belongs to the backend's static
mount. `API_BASE_URL` defaults to `http://localhost:8000` and is overridable via
`VITE_API_BASE_URL`.

**No dev proxy.** The API already whitelists `localhost:5173` and `127.0.0.1:5173` for CORS,
so the client calls it cross-origin directly. Vite's port is pinned with `strictPort: true`
— a silent fallback to 5174 would surface as an opaque CORS failure rather than a bind error.

**Pagination cursor uses rows returned, not the requested limit.** `getNextPageParam` returns
`offset + items.length`, which stays correct on a short final page. `initialPageParam` is
required by TanStack Query v5. The Load More button is guarded on `isFetching` because an
infinite query shares one cache entry across pages.

**Similarity is shown, and framed.** Scores are rendered to three decimals in a badge, with a
line under the result header explaining that CLIP's modality gap keeps good text→image
matches around 0.20–0.35 and that rank order — not magnitude — is the signal. A researcher
reading `0.31` as "31% match" would be misreading it.

**Wire types stay snake_case.** `types/api.ts` mirrors `backend/app/models/schemas.py` field
for field. Renaming to camelCase would buy idiomatic TS at the cost of a mapping layer whose
only job is to hide that the backend speaks Python; identical names keep drift greppable.

## Deviations from the scaffold and the docs

**oxlint → ESLint + Prettier.** The current `create-vite` react-ts template ships oxlint.
CLAUDE.md §3 specifies ESLint + Prettier, so oxlint was removed and a flat config added.
`src/components/ui/**` is excluded from both, since lint autofixes and reformatting would
amount to hand-editing vendored files.

**`"strict": true` set explicitly.** The template's `tsconfig.app.json` no longer includes
it. Added alongside `noUncheckedIndexedAccess` and `noImplicitOverride` per CLAUDE.md §5.2.

**`baseUrl` omitted.** The shadcn Vite install guide instructs adding `"baseUrl": "."`
next to `paths`, but TypeScript 6.0 — the version this project installs — errors on `baseUrl`
as deprecated (TS5101). `paths` alone resolves relative to the tsconfig, so it is omitted
rather than silenced with `ignoreDeprecations`.

**API client at `lib/api-client.ts`.** The task brief named `src/api/client.ts`; CLAUDE.md
§4.3 assigns the API client to `lib/`. Placed per CLAUDE.md for consistency with the two
larger conflicts above.

## Verified against the current stack

Checked against official docs and the installed versions, per CLAUDE.md §6:

- **Tailwind v4.3.3** — Vite plugin install path: `@tailwindcss/vite` in `plugins`, single
  `@import "tailwindcss"` in CSS, no `tailwind.config.js`, no PostCSS/autoprefixer.
- **shadcn CLI 4.16.2** — `init` now takes `-b/--base` (base/radix/aria) and `-p/--preset`;
  the older `--base-color` flag no longer exists. Initialised with `-b radix -p nova`, which
  uses lucide-react as its icon set.
- **TanStack Query 5.101.4** — `useInfiniteQuery` requires `initialPageParam`;
  `getNextPageParam(lastPage, allPages, lastPageParam)`.
- **React 19.2.8**, **Vite 8.2.1**, **TypeScript 6.0.2**.

## Verification status

`typecheck`, `lint`, `format:check` and `build` all pass. The UI was driven in headless
Chrome against the live API and the 25-row smoke index (`scripts/ingest.py --limit 25`):

- gallery renders 25 cards; footer reports 25 total / 25 train
- inspector opened from a grid card fetches and shows all five captions; Escape closes it
- `a dog running through shallow water` returns 25 ranked hits, top score 0.344 on a dog
  wading in water, descending sensibly
- inspector opened from a search hit shows captions plus `similarity 0.3440`
- Load More paginates 10 → 20 → 25 and disappears on the short final page (temporarily
  reducing `GALLERY_PAGE_SIZE`, since 25 rows never fill the real 50-row page)

**Not yet covered:** no automated test suite — no Vitest, no React Testing Library, no e2e.
The verification above was scripted but manual, and nothing guards against regression. The
`ErrorNotice` paths were not exercised against a real failure (the backend never errored
during the run), and the app has only been viewed at 1600×1100 — the responsive ramp below
`sm` is unverified. Image→image search and the caption/vocabulary statistics described in
the README are backend features that do not exist yet, so the UI has no surface for them.
