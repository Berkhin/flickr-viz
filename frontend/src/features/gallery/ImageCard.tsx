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

      {/*
        The *effective* collection, not the split. Without this the whole
        re-partition is invisible in the grid — the one view a researcher spends
        most of their time in. Presentational only: the card is itself a
        <button>, so nothing interactive may nest inside it.
      */}
      <Badge variant="secondary" className="absolute right-1.5 bottom-1.5 opacity-90">
        {item.collection}
      </Badge>

      {item.collection !== item.split && (
        <Badge
          variant="outline"
          className="absolute top-1.5 right-1.5 bg-background/80 opacity-90"
          title={`Moved out of the ${item.split} split`}
        >
          {item.split} →
        </Badge>
      )}
    </button>
  )
}
