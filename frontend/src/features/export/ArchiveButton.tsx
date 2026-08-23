import type { JSX } from 'react'

import { Download, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useCollections } from '@/features/collections/useCollections'
import type { ImageFilter } from '@/features/filters/image-filter'
import { useImageArchive } from '@/features/export/useExport'

type ArchiveButtonProps = {
  filter: ImageFilter
}

/**
 * Download the selected collections' actual JPEGs.
 *
 * Shown **only when at least one collection is selected**. With none selected
 * the scope is the whole corpus — around a gigabyte of Flickr8k — which is not
 * something to offer behind a one-click button nobody aimed at.
 *
 * Its scope is the full active filter, not just the collections: a caption
 * filter still narrows what comes down. The `title` says so, because a button
 * labelled with a collection count that quietly honours a second filter would
 * otherwise be a small lie.
 */
export function ArchiveButton({ filter }: ArchiveButtonProps): JSX.Element | null {
  const { data: collections } = useCollections()
  const archive = useImageArchive({ filter })

  if (filter.collections.length === 0) return null

  const selected = collections?.filter((item) => filter.collections.includes(item.id)) ?? []
  const total = selected.reduce((sum, item) => sum + item.size, 0)

  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => archive.mutate()}
        disabled={archive.isPending}
        title="Download the original JPEGs for the selected collections, as a ZIP. The caption and quality filters still apply."
      >
        {archive.isPending ? (
          <Loader2 className="animate-spin" aria-hidden="true" />
        ) : (
          <Download aria-hidden="true" />
        )}
        Download {total.toLocaleString()} images
      </Button>

      {archive.isError && (
        <span role="alert" className="text-xs text-destructive">
          {archive.error.message}
        </span>
      )}
    </>
  )
}
