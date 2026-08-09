import type { JSX } from 'react'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { GalleryItem } from '@/features/gallery/gallery-item'

type ImageCardProps = {
  item: GalleryItem
  onSelect: (item: GalleryItem) => void
}

/**
 * One clickable thumbnail in the grid.
 *
 * A real `<button>` rather than a click-handled `<div>`, so it is focusable and
 * activates on Enter/Space without re-implementing either behaviour.
 */
export function ImageCard({ item, onSelect }: ImageCardProps): JSX.Element {
  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      className={cn(
        'group relative block w-full overflow-hidden rounded-lg border border-border bg-muted',
        'transition-all hover:border-foreground/25 hover:shadow-md',
        'focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
      )}
    >
      <img
        src={item.imageUrl}
        alt={item.alt}
        loading="lazy"
        decoding="async"
        className="aspect-4/3 w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
      />

      {item.score !== undefined && (
        <Badge
          variant="default"
          className="absolute top-1.5 left-1.5 font-mono tabular-nums shadow-sm"
          title="Cosine similarity to the query"
        >
          {item.score.toFixed(3)}
        </Badge>
      )}

      <Badge variant="secondary" className="absolute right-1.5 bottom-1.5 opacity-90">
        {item.split}
      </Badge>
    </button>
  )
}
