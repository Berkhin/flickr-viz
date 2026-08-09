import type { JSX } from 'react'

import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { ErrorNotice } from '@/components/StatusPanel'
import type { GalleryItem } from '@/features/gallery/gallery-item'
import { useImageDetail } from '@/features/inspector/useImageDetail'
import { resolveImageUrl } from '@/lib/api-client'

/** Image beside captions, shared so the skeleton and the loaded state align. */
const INSPECTOR_LAYOUT = 'grid gap-6 md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]'

/** Placeholder caption rows; Flickr8k supplies five references per image. */
const SKELETON_CAPTION_COUNT = 5

type ImageInspectorDialogProps = {
  /** The selected grid item, or `null` when the inspector is closed. */
  item: GalleryItem | null
  onClose: () => void
}

/**
 * Full-size image with every reference caption.
 *
 * Built on the Radix-backed dialog primitive, which supplies the focus trap,
 * Escape handling, scroll lock and `aria-modal` wiring.
 */
export function ImageInspectorDialog({ item, onClose }: ImageInspectorDialogProps): JSX.Element {
  // Seeded from the search hit when there is one, so a result opens without a
  // second request; a grid item has no captions and does fetch.
  const { data, error, status } = useImageDetail(item?.id ?? null, item?.detail)

  return (
    <Dialog open={item !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle className="font-mono text-sm">{data?.file_name ?? item?.id}</DialogTitle>
          <DialogDescription>
            {data === undefined
              ? 'Loading reference captions…'
              : `${data.caption_count} reference caption${data.caption_count === 1 ? '' : 's'} · ${data.split} split`}
          </DialogDescription>
        </DialogHeader>

        {status === 'error' && <ErrorNotice title="Could not load this image" error={error} />}

        {status === 'pending' && (
          <div className={INSPECTOR_LAYOUT}>
            <Skeleton className="aspect-4/3 w-full rounded-lg" />
            <div className="space-y-3">
              {Array.from({ length: SKELETON_CAPTION_COUNT }, (_, index) => (
                <Skeleton key={index} className="h-12 w-full rounded-md" />
              ))}
            </div>
          </div>
        )}

        {status === 'success' && (
          <div className={INSPECTOR_LAYOUT}>
            <img
              src={resolveImageUrl(data.image_url)}
              alt={data.captions[0] ?? `Flickr8k image ${data.id}`}
              className="max-h-[70vh] w-full rounded-lg border border-border object-contain"
            />

            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="secondary">{data.split}</Badge>
                {item?.score !== undefined && (
                  <Badge className="font-mono tabular-nums">
                    similarity {item.score.toFixed(4)}
                  </Badge>
                )}
              </div>

              <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                Reference captions
              </h3>

              {/* Numbered, because the captions are five independent annotations
                  of the same image and researchers refer to them by index. */}
              <ol className="space-y-2">
                {data.captions.map((caption, index) => (
                  <li
                    key={`${data.id}-caption-${index}`}
                    className="flex gap-3 rounded-md border border-border bg-muted/40 p-3 text-sm"
                  >
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      {index + 1}
                    </span>
                    <span className="leading-relaxed">{caption}</span>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
