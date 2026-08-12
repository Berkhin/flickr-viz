/** Paginated browsing over the corpus. */

import {
  useInfiniteQuery,
  type UseInfiniteQueryResult,
  type InfiniteData,
} from '@tanstack/react-query'

import type { ImageFilter } from '@/features/filters/image-filter'
import { fetchImagePage } from '@/lib/api-client'
import { queryKeys } from '@/lib/query-keys'
import type { ImagePage } from '@/types/api'

/** Rows per request. Matches the backend's `DEFAULT_PAGE_SIZE`. */
export const GALLERY_PAGE_SIZE = 50

/**
 * Load the corpus one page at a time, accumulating pages in the cache.
 *
 * `initialPageParam` is required by TanStack Query v5 (it was inferred in v4).
 * The next offset is derived from the rows actually returned rather than from
 * the requested limit, which keeps the cursor correct on a short final page.
 *
 * The filter is part of the cache key, so changing it starts a fresh page
 * sequence from offset 0 instead of appending filtered rows to unfiltered ones.
 * Offsets index the filtered sequence server-side, so the cursor stays valid.
 */
export function useImageList(
  filter: ImageFilter,
  pageSize: number = GALLERY_PAGE_SIZE,
): UseInfiniteQueryResult<InfiniteData<ImagePage, number>, Error> {
  return useInfiniteQuery({
    queryKey: queryKeys.dataset.list(pageSize, filter),
    queryFn: ({ pageParam, signal }) =>
      fetchImagePage({ offset: pageParam, limit: pageSize, filter }, signal),
    initialPageParam: 0,
    getNextPageParam: (lastPage) =>
      lastPage.has_more ? lastPage.offset + lastPage.items.length : undefined,
  })
}
