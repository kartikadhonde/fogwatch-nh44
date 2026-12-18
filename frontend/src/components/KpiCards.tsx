import type { Summary } from '../lib/types'

function Kpi({ label, value, accent, testId }: { label: string; value: string | number; accent?: string; testId: string }) {
  return (
    <div className="rounded-lg border border-line bg-panel px-4 py-3">
      <div className="text-[11px] font-medium uppercase tracking-wider text-fog-500">{label}</div>
      <div data-testid={testId} className={`mt-1 font-mono text-2xl font-semibold tabular-nums ${accent ?? 'text-fog-100'}`}>
        {value}
      </div>
    </div>
  )
}

export function KpiCards({ summary }: { summary: Summary | null }) {
  const s = summary
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
      <Kpi testId="kpi-corridors" label="Active fog corridors" value={s?.active_corridors ?? '–'}
        accent={s && s.active_corridors > 0 ? 'text-fogred' : undefined} />
      <Kpi testId="kpi-fog-km" label="Fog km (both carriageways)" value={s?.active_fog_km ?? '–'}
        accent={s && s.active_fog_km > 0 ? 'text-fogred' : undefined} />
      <Kpi testId="kpi-alerts" label="Upstream alerts sent" value={s?.alerts_total ?? '–'}
        accent={s && s.alerts_total > 0 ? 'text-amber' : undefined} />
      <Kpi testId="kpi-vehicles" label="Vehicles tracked" value={s?.vehicles_tracked ?? '–'} />
      <Kpi testId="kpi-cells" label="Cells reporting" value={s ? `${s.cells_reporting}/120` : '–'} />
    </div>
  )
}
