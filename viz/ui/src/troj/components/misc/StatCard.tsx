/**
 * StatCard — a compact metric card: a bordered raised surface showing a label, a large tabular value, and an optional variant-tinted icon box.
 * Props: `label`, `value`, `icon?`, `variant?` (default/success/running/warning/danger/partial/cached/pending — sets the icon box tint).
 * Lives in `components/misc/`; used for summary stat tiles.
 */
import type { ReactNode } from 'react'

const iconBoxByVariant: Record<string, string> = {
  default: 'bg-status-success/10',
  success: 'bg-status-success/10',
  running: 'bg-status-running/10',
  warning: 'bg-status-warning/10',
  danger:  'bg-status-danger/10',
  partial: 'bg-status-orange/10',
  cached:  'bg-status-info/10',
  pending: 'bg-status-pending/10',
}

interface StatCardProps {
  label: string
  value: number | string
  icon?: ReactNode
  variant?: keyof typeof iconBoxByVariant
}

export default function StatCard({ label, value, icon, variant = 'default' }: StatCardProps) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-surface-raised px-3 py-2 shadow-sm">
      <div className="text-xs font-medium text-content-muted mb-1.5 truncate">{label}</div>
      <div className="flex items-center gap-2">
        {icon && (
          <div className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${iconBoxByVariant[variant]}`}>
            {icon}
          </div>
        )}
        <div className="text-lg font-bold tabular-nums text-content">{value}</div>
      </div>
    </div>
  )
}
