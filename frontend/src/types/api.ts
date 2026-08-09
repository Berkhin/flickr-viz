/**
 * TypeScript mirrors of the API's Pydantic response models.
 *
 * Field names are deliberately snake_case rather than the camelCase CLAUDE.md
 * §5.3 prescribes for TS: these types describe the wire format, and renaming
 * them here would mean maintaining a mapping layer whose only job is to hide
 * that the backend speaks Python. Keeping the names identical makes drift
 * between `backend/app/models/schemas.py` and this file greppable.
 *
 * Source of truth: backend/app/models/schemas.py.
 */

/** An image as it appears in a grid or list view (`ImageSummaryResponse`). */
export type ImageSummary = {
  id: string
  file_name: string
  /** Dataset split: `train`, `validation`, or `test` in the shipped corpus. */
  split: string
  /** Root-relative, e.g. `/images/1000268201_693b08cb0e.jpg`. */
  image_url: string
}

/** A single image with all of its reference captions (`ImageDetailResponse`). */
export type ImageDetail = ImageSummary & {
  /** Human reference captions, normally five. */
  captions: string[]
  caption_count: number
}

/** One page of summaries plus the totals a paginator needs (`ImagePageResponse`). */
export type ImagePage = {
  items: ImageSummary[]
  /** Images in the whole corpus, not just this page. */
  total: number
  offset: number
  limit: number
  has_more: boolean
}

/** Corpus-level counts (`DatasetStatsResponse`). */
export type DatasetStats = {
  total_images: number
  /** Row count per split; only splits present in the index are listed. */
  images_by_split: Record<string, number>
}

/** One ranked hit (`SearchResultResponse`). */
export type SearchResult = {
  /** Search hits carry the *full* detail record, captions included. */
  image: ImageDetail
  /** Cosine similarity in [-1, 1]; higher is a closer match. */
  score: number
}

/** The full ranked result set for one query (`SearchResponse`). */
export type SearchResponse = {
  /** The query as the backend interpreted it, after trimming. */
  query: string
  count: number
  results: SearchResult[]
}
