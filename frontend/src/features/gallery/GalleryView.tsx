import type { JSX } from 'react'

import { ImageOff, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { EmptyState, ErrorNotice } from '@/components/StatusPanel'
import { ImageGrid, ImageGridSkeleton } from '@/features/gallery/ImageGrid'
import { galleryItemFromSummary, type GalleryItem } from '@/features/gallery/gallery-item'
import { useImageList } from '@/features/gallery/useImageList'

type GalleryViewProps = {
  onSelect: (item: GalleryItem) => void
}

/** Paginated browse view over the whole corpus. */
export function GalleryView({ onSelect }: GalleryViewProps): JSX.Element {
  const { data, error, status, fetchNextPage, hasNextPage, isFetching, isFetchingNextPage } =
    useImageList()

  if (status === 'pending') return <ImageGridSkeleton />
  if (status === 'error') return <ErrorNotice title="Could not load the dataset" error={error} />

  const items = data.pages.flatMap((page) => page.items.map(galleryItemFromSummary))
  const total = data.pages[0]?.total ?? 0

  if (items.length === 0) {
    return (
      <EmptyState
        icon={<ImageOff className="size-6" />}
        title="The index is empty"
        hint="Run scripts/ingest.py to populate data/lancedb before browsing."
      />
    )
  }

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Showing <span className="font-medium text-foreground">{items.length}</span> of{' '}
        <span className="font-medium text-foreground">{total.toLocaleString()}</span> images
      </p>

      <ImageGrid items={items} onSelect={onSelect} />

      {hasNextPage && (
        <div className="flex justify-center pt-2">
          <Button
            variant="outline"
            size="lg"
            // An infinite query shares one cache entry across pages, so a second
            // concurrent fetch could clobber the first — hence the isFetching guard.
            onClick={() => void fetchNextPage()}
            disabled={isFetching}
          >
            {isFetchingNextPage && <Loader2 className="animate-spin" />}
            {isFetchingNextPage ? 'Loading…' : 'Load more'}
          </Button>
        </div>
      )}
    </div>
  )
}
