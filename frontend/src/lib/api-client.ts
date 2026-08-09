/**
 * The single place this app talks to the FastAPI backend.
 *
 * Everything here returns plain domain data or throws {@link ApiError}; no
 * component or hook constructs a URL or reads a `Response` itself.
 */

import type { DatasetStats, ImageDetail, ImagePage, SearchResponse } from '@/types/api'

/**
 * Where the API lives. Absolute rather than relative because the app is served
 * by Vite on :5173 while the API listens on :8000 — the two origins the
 * backend's CORS policy already whitelists, so no dev proxy is needed.
 */
export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

/** Mirrors `Settings.api_prefix` in backend/app/core/config.py. */
const API_PREFIX = '/api'

/**
 * Mirrors `MAX_QUERY_LENGTH` in backend/app/models/schemas.py.
 *
 * Every bound the backend enforces is mirrored in this module and nowhere else,
 * so drift between the two contracts is a one-file grep.
 */
export const MAX_QUERY_LENGTH = 500

/**
 * Status carried by an {@link ApiError} that never reached the server.
 *
 * `fetch` rejects rather than resolving when the connection is refused, so
 * there is no real status to report; `0` matches `XMLHttpRequest`'s convention
 * for the same condition and keeps callers on one error type.
 */
export const NETWORK_ERROR_STATUS = 0

/** A failed request, carrying the status so callers can branch on 404. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string, options?: ErrorOptions) {
    super(message, options)
    this.name = 'ApiError'
    this.status = status
  }
}

/** Shape FastAPI uses for a single 422 validation failure. */
type ValidationErrorItem = { msg?: unknown; loc?: unknown }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/**
 * Pull a human-readable message out of an error body.
 *
 * FastAPI is not consistent here: handled errors set `detail` to a string,
 * but request-validation failures (422) set it to an array of objects. Both
 * are flattened to one line so the UI has something to render either way.
 */
function extractDetail(body: unknown, fallback: string): string {
  if (!isRecord(body) || !('detail' in body)) return fallback

  const { detail } = body
  if (typeof detail === 'string') return detail

  if (Array.isArray(detail)) {
    const messages = (detail as ValidationErrorItem[])
      .map((item) => (typeof item.msg === 'string' ? item.msg : null))
      .filter((msg): msg is string => msg !== null)
    if (messages.length > 0) return messages.join('; ')
  }

  return fallback
}

/**
 * Perform the fetch, translating a transport failure into an {@link ApiError}.
 *
 * A refused connection is this app's most likely failure — the backend is a
 * separate process the user starts by hand — and `fetch` reports it as a bare
 * `TypeError: Failed to fetch`, which names neither the cause nor the fix.
 * An abort is re-thrown untouched: TanStack Query cancels superseded queries
 * that way and must keep seeing its own rejection.
 */
async function send(url: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init)
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause
    throw new ApiError(
      NETWORK_ERROR_STATUS,
      `Could not reach the API at ${API_BASE_URL}. Start it with ` +
        '`uvicorn app.main:app --app-dir backend`.',
      { cause },
    )
  }
}

/**
 * Issue a request and decode its JSON body.
 *
 * @param path Path below the API prefix, e.g. `/dataset/stats`.
 * @param init Extra fetch options; `signal` is supplied by TanStack Query so
 *   an abandoned query (a superseded search, an unmounted dialog) cancels the
 *   in-flight request rather than resolving into a discarded cache entry.
 * @throws ApiError When the response status is not 2xx, or the server could
 *   not be reached at all.
 */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(`${API_BASE_URL}${API_PREFIX}${path}`, init)

  if (!response.ok) {
    // A body is not guaranteed on every error path, so parsing is best-effort.
    const body: unknown = await response.json().catch(() => null)
    throw new ApiError(response.status, extractDetail(body, response.statusText))
  }

  return (await response.json()) as T
}

/**
 * Turn a backend `image_url` into something an `<img src>` can load.
 *
 * The API returns image URLs root-relative (`/images/foo.jpg`) on purpose, so
 * the client never composes a path from `file_name` and cannot get the static
 * mount point wrong. All this does is resolve that against the API origin.
 */
export function resolveImageUrl(imageUrl: string): string {
  return `${API_BASE_URL}${imageUrl}`
}

/** Fetch the total image count and per-split breakdown. */
export function fetchDatasetStats(signal?: AbortSignal): Promise<DatasetStats> {
  return request<DatasetStats>('/dataset/stats', { signal })
}

/** Fetch one page of image summaries. */
export function fetchImagePage(
  params: { offset: number; limit: number },
  signal?: AbortSignal,
): Promise<ImagePage> {
  const search = new URLSearchParams({
    offset: String(params.offset),
    limit: String(params.limit),
  })
  return request<ImagePage>(`/dataset?${search.toString()}`, { signal })
}

/** Fetch a single image with all of its reference captions. */
export function fetchImageDetail(imageId: string, signal?: AbortSignal): Promise<ImageDetail> {
  return request<ImageDetail>(`/dataset/${encodeURIComponent(imageId)}`, { signal })
}

/** Rank images by CLIP similarity to a natural-language query. */
export function searchImages(
  params: { query: string; limit: number },
  signal?: AbortSignal,
): Promise<SearchResponse> {
  return request<SearchResponse>('/search', {
    method: 'POST',
    // Content-Type is the only header the API's CORS policy allows.
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
    signal,
  })
}
