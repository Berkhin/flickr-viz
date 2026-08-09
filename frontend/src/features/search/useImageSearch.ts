/** CLIP text→image semantic search. */

import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import { searchImages } from '@/lib/api-client'
import { queryKeys } from '@/lib/query-keys'
import type { SearchResponse } from '@/types/api'

/** Hits requested per query. Well under the backend's `MAX_SEARCH_LIMIT` of 100. */
export const SEARCH_RESULT_LIMIT = 30

/**
 * Rank images against a natural-language query.
 *
 * Disabled on an empty query so clearing the search bar drops straight back to
 * the browse view without firing a request. Each distinct query is its own
 * cache entry, so re-running a previous search is instant — worth having, since
 * the backend has to run a CPU forward pass through CLIP's text encoder.
 *
 * @param query Trimmed search string; `''` means "not searching".
 * @param limit Maximum hits to return.
 */
export function useImageSearch(
  query: string,
  limit: number = SEARCH_RESULT_LIMIT,
): UseQueryResult<SearchResponse, Error> {
  return useQuery({
    queryKey: queryKeys.search.query(query, limit),
    queryFn: ({ signal }) => searchImages({ query, limit }, signal),
    enabled: query.length > 0,
  })
}
