import type { JSX } from 'react'

import { Download, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import type { ImageFilter } from '@/features/filters/image-filter'
import { useImageArchive } from '@/features/export/useExport'
import { useFilteredTotal } from '@/features/gallery/useImageList'
import { useDatasetStats } from '@/features/stats/useDatasetStats'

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
 * The number on the label is the count under the **full** active filter, read
 * from the same query the grid paginates. It used to sum `collection.size`,
 * which ignored the caption and quality filters the endpoint honours — so the
 * button could promise 5 982 images and deliver 300. Worse, `train` alone is
 * above the archive ceiling, so that promise was one the server was guaranteed
 * to answer with a 413.
 *
 * Over the ceiling the button is disabled and says the numbers, rather than
 * letting the user find the cap by starting a download that cannot finish.
 */
export function ArchiveButton({ filter }: ArchiveButtonProps): JSX.Element | null {
  const { data: stats } = useDatasetStats()
  const inScope = useFilteredTotal(filter)
  const archive = useImageArchive({ filter })

  if (filter.collections.length === 0) return null

  const ceiling = stats?.max_archive_images
  // Until either number lands, the button stays disabled rather than guessing:
  // both possible guesses are wrong in a way the user only discovers by waiting.
  const known = inScope !== undefined && ceiling !== undefined
  const overCeiling = known && inScope > ceiling

  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => archive.mutate()}
        disabled={archive.isPending || !known || overCeiling || inScope === 0}
        title={
          overCeiling
            ? `${inScope.toLocaleString()} images are in scope, above this server's archive limit of ${ceiling.toLocaleString()}. Narrow the filter and try again.`
            : 'Download the original JPEGs for everything matching the active filter, as a ZIP. The caption and quality filters count too.'
        }
      >
        {archive.isPending ? (
          <Loader2 className="animate-spin" aria-hidden="true" />
        ) : (
          <Download aria-hidden="true" />
        )}
        {inScope === undefined
          ? 'Download images'
          : `Download ${inScope.toLocaleString()} image${inScope === 1 ? '' : 's'}`}
      </Button>

      {archive.isError && (
        <span role="alert" className="text-xs text-destructive">
          {archive.error.message}
        </span>
      )}
    </>
  )
}
