import type { Health } from '../lib/types'

export function HealthBadge({ health, error }: { health: Health | null; error: string | null }) {
  const up = !!health && !error
  return (
    <div
      role="status"
      className={`flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-xs ${
        up ? 'border-clear/40 bg-clear/10 text-clear' : 'border-fogred/40 bg-fogred/10 text-fogred'
      }`}
      title={error ?? undefined}
    >
      <span className={`h-2 w-2 rounded-full ${up ? 'bg-clear' : 'bg-fogred'}`} />
      {up ? `API ${health!.region} · ${health!.transport}` : 'API unreachable'}
    </div>
  )
}
