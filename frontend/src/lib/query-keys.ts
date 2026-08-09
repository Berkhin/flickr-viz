/**
 * Central query-key factory.
 *
 * Keys are built here rather than inline at each `useQuery` call so that a
 * cache entry can be found and invalidated from anywhere without re-deriving
 * the array literal — and so a typo produces a type error instead of a silent
 * second cache entry.
 */

export const queryKeys = {
  dataset: {
    all: ['dataset'] as const,
    stats: () => [...queryKeys.dataset.all, 'stats'] as const,
    list: (pageSize: number) => [...queryKeys.dataset.all, 'list', { pageSize }] as const,
    detail: (imageId: string) => [...queryKeys.dataset.all, 'detail', imageId] as const,
  },
  search: {
    all: ['search'] as const,
    query: (query: string, limit: number) => [...queryKeys.search.all, { query, limit }] as const,
  },
} as const
