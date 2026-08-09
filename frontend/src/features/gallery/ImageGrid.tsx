import type { JSX } from 'react'

import { Skeleton } from '@/components/ui/skeleton'
import { ImageCard } from '@/features/gallery/ImageCard'
import type { GalleryItem } from '@/features/gallery/gallery-item'

/** Shared column ramp, so the grid and its loading skeleton stay aligned. */
const GRID_CLASSES = 'grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5'

type ImageGridProps = {
  items: GalleryItem[]
  onSelect: (item: GalleryItem) => void
}

/** Responsive thumbnail grid. Presentational only — it fetches nothing. */
export function ImageGrid({ items, onSelect }: ImageGridProps): JSX.Element {
  return (
    <ul className={GRID_CLASSES}>
      {items.map((item) => (
        <li key={item.id}>
          <ImageCard item={item} onSelect={onSelect} />
        </li>
      ))}
    </ul>
  )
}

/** Placeholder grid shown while the first page is in flight. */
export function ImageGridSkeleton({ count = 20 }: { count?: number }): JSX.Element {
  return (
    <div className={GRID_CLASSES} aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <Skeleton key={index} className="aspect-4/3 w-full rounded-lg" />
      ))}
    </div>
  )
}
