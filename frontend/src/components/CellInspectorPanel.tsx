import { CLASS_STYLE, NO_DATA_COLOR, dirLabel, pct } from '../lib/style'
import type { Cell } from '../lib/types'

const SIGNALS: { key: keyof Cell['signals']; label: string; weight: number }[] = [
  { key: 's_drop', label: 'Speed Drop', weight: 0.35 },
  { key: 's_bidir', label: 'Bidirectional', weight: 0.3 },
  { key: 's_crawl', label: 'Crawl Stability', weight: 0.17 },
  { key: 's_spread', label: 'Spatial Spread', weight: 0.18 },
]

const FALLBACK_STYLE = {
  color: NO_DATA_COLOR,
  label: 'Unknown',
  pill: 'bg-ink text-fog-300 border-line',
}

function formatPingAge(lastPingMs: number): string {
  if (!lastPingMs) return 'no pings'
  const sec = Math.max(0, Math.round((Date.now() - lastPingMs) / 1000))
  if (sec < 60) return `${sec}s ago`
  return `${Math.floor(sec / 60)}m ${sec % 60}s ago`
}

interface Props {
  cell: Cell | null
  selected?: { dir: string; km: number } | null
  onSelectCell?: (dir: string, km: number) => void
}

function CellPicker({ selected, onSelectCell }: Pick<Props, 'selected' | 'onSelectCell'>) {
  if (!onSelectCell) return null
  const dir = selected?.dir ?? 'NH44#NB'
  const km = selected?.km ?? 30
  return (
    <div className="mb-3 flex items-center gap-2 text-xs">
      <label className="text-fog-500" htmlFor="cell-dir">Dir</label>
      <select
        id="cell-dir"
        value={dir}
        onChange={(e) => onSelectCell(e.target.value, km)}
        className="rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-fog-100"
      >
        <option value="NH44#NB">NB</option>
        <option value="NH44#SB">SB</option>
      </select>
      <label className="text-fog-500" htmlFor="cell-km">km</label>
      <input
        id="cell-km"
        type="number"
        min={0}
        max={59}
        value={km}
        onChange={(e) => {
          const next = Math.max(0, Math.min(59, Number(e.target.value) || 0))
          onSelectCell(dir, next)
        }}
        className="w-16 rounded border border-line bg-ink px-1.5 py-0.5 font-mono text-fog-100"
      />
    </div>
  )
}

export function CellInspectorPanel({ cell, selected, onSelectCell }: Props) {
  if (!cell)
    return (
      <section className="rounded-lg border border-line bg-panel p-4 text-sm text-fog-500">
        <CellPicker selected={selected} onSelectCell={onSelectCell} />
        Click a cell on the map to inspect its four fog signals.
      </section>
    )
  const st = CLASS_STYLE[cell.classification] ?? FALLBACK_STYLE
  const isStale = Boolean(cell.stale)
  return (
    <section className="rounded-lg border border-line bg-panel p-4" aria-label="Cell inspector">
      <CellPicker selected={{ dir: cell.corridor_dir, km: cell.km_index }} onSelectCell={onSelectCell} />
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
        <div className="flex flex-col items-end gap-1">
          <span data-testid="class-pill" className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium ${st.pill}`}>
            {cell.classification}
          </span>
          {isStale && (
            <span data-testid="stale-pill" className="rounded border border-amber/40 bg-amber/10 px-1.5 py-0.5 font-mono text-[10px] text-amber">
              STALE · {formatPingAge(cell.last_ping_ms)}
            </span>
          )}
        </div>
      </div>
      <div className="mt-3 flex items-baseline gap-2">
        <span className="text-xs text-fog-500">Fog score</span>
        <span data-testid="fog-score" className="font-mono text-xl font-semibold" style={{ color: st.color }}>
          {cell.fog_score.toFixed(2)}
        </span>
        {cell.classification === 'JAM_STOP_AND_GO' && (
          <span className="font-mono text-[10px] text-violet">(capped · non-fog)</span>
        )}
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
