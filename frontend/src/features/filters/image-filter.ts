/**
 * The corpus narrowing shared by browsing, search and export.
 *
 * One shape, three consumers, three wire formats: repeated query parameters for
 * `GET /api/dataset`, body fields for `POST /api/search`, and a stable object
 * for the TanStack Query cache key. Keeping all three conversions here is what
 * stops a hook from hand-rolling a `URLSearchParams` and drifting from the
 * backend contract.
 *
 * Mirrors `ImageFilter` in backend/app/models/domain.py.
 */

import type { QualityFlag } from '@/types/api'

/** Mirrors `MAX_CAPTION_FILTER_LENGTH` in backend/app/models/schemas.py. */
export const MAX_CAPTION_FILTER_LENGTH = 100

export type ImageFilter = {
  /** Splits to keep. Empty means every split. */
  splits: readonly string[]
  /**
   * Case-insensitive substring a caption must contain. `''` means "no caption
   * filter" — the backend rejects an empty string, so it is dropped rather than
   * sent, and this type stays free of a second empty-ish value to check for.
   */
  captionContains: string
  /**
   * A finding from the offline data-quality pass. `null` means no such
   * narrowing. Unlike the other two this is not a property of a row — the
   * backend resolves it to a set of ids — but from here it is just another
   * filter dimension, which is the point.
   */
  qualityFlag: QualityFlag | null
}

export const EMPTY_IMAGE_FILTER: ImageFilter = {
  splits: [],
  captionContains: '',
  qualityFlag: null,
}

/** Whether this filter would narrow anything. */
export function isFilterActive(filter: ImageFilter): boolean {
  return (
    filter.splits.length > 0 || filter.captionContains.length > 0 || filter.qualityFlag !== null
  )
}

/**
 * A canonical, order-independent value to hash into a query key.
 *
 * TanStack Query hashes object keys in sorted order but preserves array order,
 * so without sorting, selecting `train` then `test` and `test` then `train`
 * would be two cache entries for one result set.
 */
export function filterCacheKey(filter: ImageFilter): {
  splits: string[]
  captionContains: string
  qualityFlag: QualityFlag | null
} {
  return {
    splits: [...filter.splits].sort(),
    captionContains: filter.captionContains,
    qualityFlag: filter.qualityFlag,
  }
}

/** Append the filter to a query string, omitting parts that are not set. */
export function appendFilterParams(search: URLSearchParams, filter: ImageFilter): void {
  for (const split of filter.splits) search.append('split', split)
  if (filter.captionContains.length > 0) {
    search.set('caption_contains', filter.captionContains)
  }
  if (filter.qualityFlag !== null) search.set('quality_flag', filter.qualityFlag)
}

/**
 * The filter as JSON body fields.
 *
 * `caption_contains` is `null` rather than absent when unset: the backend
 * declares it optional-and-nullable, and an explicit null documents at the wire
 * level that no filter was intended.
 */
export function filterRequestFields(filter: ImageFilter): {
  splits: string[]
  caption_contains: string | null
  quality_flag: QualityFlag | null
} {
  return {
    splits: [...filter.splits],
    caption_contains: filter.captionContains.length > 0 ? filter.captionContains : null,
    quality_flag: filter.qualityFlag,
  }
}

/** Return the filter with one split toggled on or off. */
export function toggleSplit(filter: ImageFilter, split: string): ImageFilter {
  const splits = filter.splits.includes(split)
    ? filter.splits.filter((candidate) => candidate !== split)
    : [...filter.splits, split]
  return { ...filter, splits }
}

/** Return the filter with a quality flag set, or cleared when it was already active. */
export function toggleQualityFlag(filter: ImageFilter, flag: QualityFlag): ImageFilter {
  return { ...filter, qualityFlag: filter.qualityFlag === flag ? null : flag }
}
