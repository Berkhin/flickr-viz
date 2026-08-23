/**
 * The view model the image grid renders.
 *
 * Browsing and searching return different payloads — summaries without
 * captions, and ranked hits that carry the full detail record — but they are
 * displayed by the same grid. Normalising both into one shape here keeps that
 * difference out of the components (CLAUDE.md §4.3: no business logic in JSX).
 */

import { resolveImageUrl } from '@/lib/api-client'
import type { ImageDetail, ImageSummary, SearchResult } from '@/types/api'

export type GalleryItem = {
  id: string
  /** Absolute URL, ready for `<img src>`. */
  imageUrl: string
  /** Alternative text; a caption when the payload carried one. */
  alt: string
  /** The dataset's own partition. Immutable ground truth. */
  split: string
  /** Effective collection. Equal to `split` unless the image was moved. */
  collection: string
  /** Cosine similarity — present only for search hits. */
  score?: number
  /**
   * The full record, when the payload already contained it. Search responses
   * embed every hit's captions, so the inspector can open on a search result
   * without a second round trip.
   */
  detail?: ImageDetail
}

/**
 * Describe an image that arrived without captions.
 *
 * CLAUDE.md §5.2 asks for the caption as alt text, but `GET /api/dataset`
 * returns summaries only. Naming the id keeps the text useful to a screen
 * reader — and unique, which "Dataset image" alone would not be.
 */
function fallbackAlt(summary: ImageSummary): string {
  return `Flickr8k image ${summary.id} (${summary.split} split)`
}

/** Build a grid item from a browse-view summary. */
export function galleryItemFromSummary(summary: ImageSummary): GalleryItem {
  return {
    id: summary.id,
    imageUrl: resolveImageUrl(summary.image_url),
    alt: fallbackAlt(summary),
    split: summary.split,
    collection: summary.collection,
  }
}

/** Build a grid item from a ranked search hit. */
export function galleryItemFromSearchResult(result: SearchResult): GalleryItem {
  const { image, score } = result
  // Indexing is guarded rather than asserted: `noUncheckedIndexedAccess` is on,
  // and caption_count is not structurally guaranteed to be non-zero.
  const firstCaption = image.captions[0]

  return {
    id: image.id,
    imageUrl: resolveImageUrl(image.image_url),
    alt: firstCaption ?? fallbackAlt(image),
    split: image.split,
    collection: image.collection,
    score,
    detail: image,
  }
}
