import type { JSX } from 'react'

import { Database } from 'lucide-react'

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
        </>
      )}
    </div>
  )
}
