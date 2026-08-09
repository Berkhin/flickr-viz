/** Single-image inspection: the full record with every reference caption. */

import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import { fetchImageDetail } from '@/lib/api-client'
import { queryKeys } from '@/lib/query-keys'
import type { ImageDetail } from '@/types/api'

/**
 * Fetch one image's detail record.
 *
 * @param imageId Image to inspect, or `null` when nothing is selected — the
 *   query stays disabled rather than the caller conditionally calling a hook.
 * @param seed A detail record the caller already holds. Search responses embed
 *   the full record for every hit, so opening the inspector on a search result
 *   can render immediately instead of re-fetching what is already in memory.
 *   Passed as `initialData`, which seeds the shared cache entry, so a later
 *   visit to the same image from the browse grid is served from it too.
 */
export function useImageDetail(
  imageId: string | null,
  seed?: ImageDetail,
): UseQueryResult<ImageDetail, Error> {
  return useQuery({
    queryKey: queryKeys.dataset.detail(imageId ?? ''),
    queryFn: ({ signal }) => {
      // Unreachable while `enabled` is false; throwing keeps the id non-null
      // without a non-null assertion.
      if (imageId === null) throw new Error('useImageDetail: no image selected')
      return fetchImageDetail(imageId, signal)
    },
    enabled: imageId !== null,
    initialData: seed,
  })
}
