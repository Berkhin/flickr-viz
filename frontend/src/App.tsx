import { useState, type JSX } from 'react'

import { useIsFetching } from '@tanstack/react-query'

import { GalleryView } from '@/features/gallery/GalleryView'
import type { GalleryItem } from '@/features/gallery/gallery-item'
import { ImageInspectorDialog } from '@/features/inspector/ImageInspectorDialog'
import { SearchBar } from '@/features/search/SearchBar'
import { SearchResultsView } from '@/features/search/SearchResultsView'
import { DatasetStatsBar } from '@/features/stats/DatasetStatsBar'
import { queryKeys } from '@/lib/query-keys'
import { cn } from '@/lib/utils'

/** Shared measure, so header, main and footer stay on one column edge. */
const SHELL_CONTAINER = 'mx-auto w-full max-w-[1600px] px-6'

/** Translucent treatment shared by the two sticky bars. */
const SHELL_BAR = 'border-border bg-background/85 backdrop-blur-sm'

/**
 * Application shell.
 *
 * Owns exactly two pieces of client state — the submitted query and the
 * selected image. Everything else is server state, and that belongs to
 * TanStack Query rather than to a store (CLAUDE.md §4.3).
 */
export function App(): JSX.Element {
  const [activeQuery, setActiveQuery] = useState('')
  const [selectedItem, setSelectedItem] = useState<GalleryItem | null>(null)

  // Read from the cache rather than lifting the search query out of its view,
  // so the header can show progress without owning the request.
  const isSearching = useIsFetching({ queryKey: queryKeys.search.all }) > 0

  return (
    <div className="flex min-h-svh flex-col bg-background">
      <header className={cn('sticky top-0 z-40 border-b', SHELL_BAR)}>
        <div className={cn(SHELL_CONTAINER, 'flex flex-col gap-4 py-4')}>
          <div className="flex items-baseline gap-3">
            <h1 className="font-heading text-lg font-semibold">Flickr8k Explorer</h1>
            <p className="text-sm text-muted-foreground">
              Browse and semantically search the corpus
            </p>
          </div>

          <SearchBar
            activeQuery={activeQuery}
            onSubmit={setActiveQuery}
            onClear={() => setActiveQuery('')}
            isSearching={isSearching}
          />
        </div>
      </header>

      <main className={cn(SHELL_CONTAINER, 'flex-1 py-8')}>
        {activeQuery === '' ? (
          <GalleryView onSelect={setSelectedItem} />
        ) : (
          <SearchResultsView query={activeQuery} onSelect={setSelectedItem} />
        )}
      </main>

      <footer className={cn('sticky bottom-0 border-t', SHELL_BAR)}>
        <div className={cn(SHELL_CONTAINER, 'py-3')}>
          <DatasetStatsBar />
        </div>
      </footer>

      <ImageInspectorDialog item={selectedItem} onClose={() => setSelectedItem(null)} />
    </div>
  )
}
