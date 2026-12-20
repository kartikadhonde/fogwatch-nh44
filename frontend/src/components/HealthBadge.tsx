import type { Health } from '../lib/types'

export function HealthBadge({
  health,
  error,
  degraded = false,
}: {
  health: Health | null
  error: string | null
  degraded?: boolean
}) {
  const up = !!health && !error && !degraded
  const partial = !!health && degraded
  const tone = up
    ? 'border-clear/40 bg-clear/10 text-clear'
    : partial
      ? 'border-amber/40 bg-amber/10 text-amber'
      : 'border-fogred/40 bg-fogred/10 text-fogred'
  const dot = up ? 'bg-clear' : partial ? 'bg-amber' : 'bg-fogred'
  const label = up
    ? `API ${health!.region} · ${health!.transport}`
    : partial
      ? `API ${health!.region} · degraded`
      : 'API unreachable'
  return (
    <div role="status" className={`flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-xs ${tone}`} title={error ?? undefined}>
      <span className={`h-2 w-2 rounded-full ${dot}`} />
      {label}
    </div>
  )
}
