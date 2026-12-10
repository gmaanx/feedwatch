interface StatusBadgeProps {
  status: string
  label?: string
}

const DOT_MAP: Record<string, string> = {
  succeeded: 'bg-emerald-600',
  healthy: 'bg-emerald-600',
  active: 'bg-emerald-600',
  running: 'bg-teal-600',
  ready: 'bg-emerald-600',
  enabled: 'bg-emerald-600',
  valid: 'bg-emerald-600',
  partial: 'bg-amber-500',
  paused: 'bg-amber-500',
  warning: 'bg-amber-500',
  degraded: 'bg-amber-500',
  missing: 'bg-amber-600',
  failed: 'bg-red-600',
  error: 'bg-red-600',
  critical: 'bg-red-700',
  disabled: 'bg-zinc-400',
  stopped: 'bg-zinc-400',
  resolved: 'bg-zinc-400',
  info: 'bg-sky-600',
}

export function StatusBadge({ status, label }: StatusBadgeProps) {
  const key = status.toLowerCase()
  const dotColor = DOT_MAP[key] ?? 'bg-zinc-400'
  const text = label ?? key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ')

  return (
    <span className="inline-flex items-center gap-2 text-xs font-medium text-zinc-700">
      <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} aria-hidden="true" />
      <span>{text}</span>
    </span>
  )
}
