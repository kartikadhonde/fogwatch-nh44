import { CLASS_STYLE, dirLabel, pct } from '../lib/style'
import type { Cell } from '../lib/types'

const SIGNALS: { key: keyof Cell['signals']; label: string; weight: number }[] = [
  { key: 's_drop', label: 'Speed Drop', weight: 0.35 },
  { key: 's_bidir', label: 'Bidirectional', weight: 0.3 },
  { key: 's_crawl', label: 'Crawl Stability', weight: 0.17 },
  { key: 's_spread', label: 'Spatial Spread', weight: 0.18 },
]

export function CellInspectorPanel({ cell }: { cell: Cell | null }) {
  if (!cell)
    return (
      <section className="rounded-lg border border-line bg-panel p-4 text-sm text-fog-500">
        Click a cell on the map to inspect its four fog signals.
      </section>
    )
  const st = CLASS_STYLE[cell.classification]
  return (
    <section className="rounded-lg border border-line bg-panel p-4" aria-label="Cell inspector">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">
            {dirLabel(cell.corridor_dir)} · km {cell.km_index}–{cell.km_index + 1}
          </h2>
          <p className="font-mono text-xs text-fog-500">
            {cell.mean_speed_kmh.toFixed(1)} km/h (σ {cell.std_speed_kmh.toFixed(1)}) · baseline{' '}
            {cell.baseline_speed_kmh} · {cell.unique_vehicles} veh
          </p>
        </div>
        <span data-testid="class-pill" className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium ${st.pill}`}>
          {cell.classification}
        </span>
      </div>
      <div className="mt-3 flex items-baseline gap-2">
        <span className="text-xs text-fog-500">Fog score</span>
        <span data-testid="fog-score" className="font-mono text-xl font-semibold" style={{ color: st.color }}>
          {cell.fog_score.toFixed(2)}
        </span>
      </div>
      <ul className="mt-3 space-y-2">
        {SIGNALS.map((s) => {
          const v = cell.signals?.[s.key] ?? 0
          return (
            <li key={s.key}>
              <div className="flex justify-between text-xs">
                <span className="text-fog-300">{s.label} <span className="text-fog-500">×{s.weight}</span></span>
                <span data-testid={`sig-${s.key}`} className="font-mono">{pct(v)}</span>
              </div>
              <div className="mt-1 h-1.5 rounded bg-ink" role="meter" aria-label={s.label}
                aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v * 100)}>
                <div className="h-1.5 rounded" style={{ width: pct(v), background: st.color }} />
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
