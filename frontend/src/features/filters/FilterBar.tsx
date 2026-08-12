import { useEffect, useState, type JSX, type ReactNode } from 'react'

import { AlertTriangle, Copy, FileWarning, FilterX, Tag } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { useDebouncedValue } from '@/features/filters/useDebouncedValue'
import {
  EMPTY_IMAGE_FILTER,
  MAX_CAPTION_FILTER_LENGTH,
  isFilterActive,
  toggleQualityFlag,
  toggleSplit,
  type ImageFilter,
} from '@/features/filters/image-filter'
import { useDatasetStats } from '@/features/stats/useDatasetStats'
import { cn } from '@/lib/utils'
import type { QualityFlag } from '@/types/api'

/** Quiet period before a caption keystroke becomes a request. */
const CAPTION_DEBOUNCE_MS = 300

/**
 * The data-quality findings, as controls.
 *
 * Each is a *finding* rather than a property — the offline pass computed it —
 * but presenting them here, beside the split and caption filters, is what makes
 * them reachable through the grid, the map and the export instead of needing a
 * report view of their own.
 */
const QUALITY_FLAGS: readonly {
  flag: QualityFlag
  label: string
  icon: typeof Copy
  title: string
}[] = [
  {
    flag: 'near-duplicate',
    label: 'Near-duplicates',
    icon: Copy,
    title: 'Images with another image above the duplicate threshold in CLIP space',
  },
  {
    flag: 'cross-split-duplicate',
    label: 'Split leakage',
    icon: AlertTriangle,
    title:
      'Near-duplicates that sit in different splits — evaluating on these measures memorisation',
  },
  {
    flag: 'weak-captions',
    label: 'Weak captions',
    icon: FileWarning,
    title: 'Images their own captions retrieve worst — a review queue for the annotations',
  },
]

type FilterBarProps = {
  filter: ImageFilter
  onChange: (filter: ImageFilter) => void
}

type ChipProps = {
  selected: boolean
  onToggle: () => void
  title?: string
  children: ReactNode
}

/** Shared toggle affordance, so a split and a finding read as the same kind of control. */
function Chip({ selected, onToggle, title, children }: ChipProps): JSX.Element {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-pressed={selected}
      title={title}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors',
        'focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
        selected
          ? 'border-transparent bg-primary text-primary-foreground'
          : 'border-border text-muted-foreground hover:border-foreground/25 hover:text-foreground',
      )}
    >
      {children}
    </button>
  )
}

type SplitChipProps = {
  split: string
  count: number
  selected: boolean
  onToggle: () => void
}

/** One split, as a toggle. */
function SplitChip({ split, count, selected, onToggle }: SplitChipProps): JSX.Element {
  return (
    <Chip selected={selected} onToggle={onToggle}>
      {split}
      <span className="font-mono tabular-nums opacity-70">{count.toLocaleString()}</span>
    </Chip>
  )
}

/**
 * Corpus filters, applied to both the browse grid and the ranked search.
 *
 * The split list is read from the stats endpoint rather than hardcoded: a
 * `--limit`ed ingestion run legitimately contains only `train`, and offering a
 * `test` toggle that can only ever return nothing would be a lie about the
 * data.
 *
 * The caption field keeps a local draft and lifts it on a debounce, because
 * every commit costs the backend a filtered scan plus a count. That draft is
 * the reason "Clear filters" lives here and not in the parent: clearing from
 * outside would leave stale text in the box, which the next debounce would
 * helpfully push straight back up.
 *
 * The quality row appears only when the offline analysis exists. A control that
 * can only ever return nothing is worse than no control — and unlike the split
 * list, whose absence would be invisible, these are the findings the tool most
 * wants to lead with when they are available.
 */
export function FilterBar({ filter, onChange }: FilterBarProps): JSX.Element {
  const { data, status } = useDatasetStats()
  const [captionDraft, setCaptionDraft] = useState(filter.captionContains)
  const debouncedCaption = useDebouncedValue(captionDraft.trim(), CAPTION_DEBOUNCE_MS)

  useEffect(() => {
    // Guarded rather than unconditional: `filter` is a fresh object on every
    // parent render, so without this the effect would republish on each one.
    if (debouncedCaption === filter.captionContains) return
    onChange({ ...filter, captionContains: debouncedCaption })
  }, [debouncedCaption, filter, onChange])

  const handleClear = (): void => {
    setCaptionDraft('')
    onChange(EMPTY_IMAGE_FILTER)
  }

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Split
        </span>
        {status === 'success' ? (
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(data.images_by_split).map(([split, count]) => (
              <SplitChip
                key={split}
                split={split}
                count={count}
                selected={filter.splits.includes(split)}
                onToggle={() => onChange(toggleSplit(filter, split))}
              />
            ))}
          </div>
        ) : (
          <Skeleton className="h-6 w-40" />
        )}
      </div>

      <div className="relative min-w-56 flex-1">
        <Tag
          className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
          aria-hidden="true"
        />
        <Input
          type="search"
          value={captionDraft}
          onChange={(event) => setCaptionDraft(event.target.value)}
          maxLength={MAX_CAPTION_FILTER_LENGTH}
          placeholder="Caption contains… (literal text, not semantic)"
          aria-label="Filter by caption text"
          className="h-8 pl-8"
        />
      </div>

      {status === 'success' && data.analysis_available && (
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            Quality
          </span>
          <div className="flex flex-wrap gap-1.5">
            {QUALITY_FLAGS.map(({ flag, label, icon: Icon, title }) => (
              <Chip
                key={flag}
                selected={filter.qualityFlag === flag}
                onToggle={() => onChange(toggleQualityFlag(filter, flag))}
                title={title}
              >
                <Icon className="size-3" aria-hidden="true" />
                {label}
              </Chip>
            ))}
          </div>
        </div>
      )}

      {isFilterActive(filter) && (
        <Button type="button" variant="ghost" size="sm" onClick={handleClear}>
          <FilterX aria-hidden="true" />
          Clear filters
        </Button>
      )}
    </div>
  )
}
