import type { JSX } from 'react'

import { AlertTriangle, Database } from 'lucide-react'

import { Skeleton } from '@/components/ui/skeleton'

import { useDatasetStats } from '@/features/stats/useDatasetStats'

type StatItemProps = {
  label: string
  value: number
}

/** One labelled count in the footer. */
function StatItem({ label, value }: StatItemProps): JSX.Element {
  return (
    <div className="flex items-baseline gap-2">
      <span className="text-xs tracking-wide text-muted-foreground uppercase">{label}</span>
      <span className="font-mono text-sm font-medium tabular-nums">{value.toLocaleString()}</span>
    </div>
  )
}

/**
 * Corpus totals and per-split breakdown.
 *
 * A failure here is deliberately quiet: the stats are contextual, and blocking
 * the gallery behind a broken counter would be the wrong trade.
 */
export function DatasetStatsBar(): JSX.Element | null {
  const { data, status } = useDatasetStats()

  if (status === 'error') return null

  return (
    <div className="flex flex-wrap items-center gap-x-8 gap-y-2">
      <div className="flex items-center gap-2 text-muted-foreground">
        <Database className="size-4" aria-hidden="true" />
        <span className="text-xs font-medium tracking-wide uppercase">Flickr8k</span>
      </div>

      {status === 'pending' ? (
        <Skeleton className="h-5 w-64" />
      ) : (
        <>
          <StatItem label="Total images" value={data.total_images} />
          {Object.entries(data.images_by_split).map(([split, count]) => (
            <StatItem key={split} label={split} value={count} />
          ))}

          {data.caption_retrieval !== null && (
            <div
              className="flex items-baseline gap-2"
              title={`Fraction of the corpus's own ${data.caption_retrieval.captions.toLocaleString()} captions that rank their image first. The standard text-to-image retrieval metric, measured on this dataset with this model.`}
            >
              <span className="text-xs tracking-wide text-muted-foreground uppercase">
                Caption R@1
              </span>
              <span className="font-mono text-sm font-medium tabular-nums">
                {(data.caption_retrieval.recall_at_1 * 100).toFixed(1)}%
              </span>
            </div>
          )}

          {/* Called out rather than shown as one more count: a near-duplicate
              spanning two splits is the one number here that should change what
              somebody does next. */}
          {data.cross_split_duplicate_pairs !== null && data.cross_split_duplicate_pairs > 0 && (
            <div
              className="flex items-center gap-2 text-destructive"
              title="Near-duplicate pairs whose two images sit in different splits. Evaluating on those test images measures memorisation, not generalisation."
            >
              <AlertTriangle className="size-3.5" aria-hidden="true" />
              <span className="text-xs tracking-wide uppercase">Split leakage</span>
              <span className="font-mono text-sm font-medium tabular-nums">
                {data.cross_split_duplicate_pairs.toLocaleString()} pairs
              </span>
            </div>
          )}
        </>
      )}
    </div>
  )
}
