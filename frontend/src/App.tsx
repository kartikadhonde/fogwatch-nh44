import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './lib/apiClient'
import { useDashboard } from './lib/useDashboard'
import type { ScenarioId } from './lib/types'
import { HealthBadge } from './components/HealthBadge'
import { KpiCards } from './components/KpiCards'
import { CorridorMap } from './components/CorridorMap'
import { ScenarioDeck } from './components/ScenarioDeck'
import { CellInspectorPanel } from './components/CellInspectorPanel'
import { AlertFeedPanel } from './components/AlertFeedPanel'
import { CorridorList } from './components/CorridorList'
import { CLASS_STYLE, NO_DATA_COLOR } from './lib/style'

function formatAge(ts: number, now: number): string {
  const sec = Math.max(0, Math.round((now - ts) / 1000))
  if (sec < 60) return `${sec}s ago`
  return `${Math.floor(sec / 60)}m ${sec % 60}s ago`
}

export default function App() {
  const d = useDashboard()
  const [sel, setSel] = useState<{ dir: string; km: number } | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const followUpRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => () => clearTimeout(followUpRef.current), [])

  useEffect(() => {
    if (!d.error && !d.isOffline) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [d.error, d.isOffline])

  const selectedCell = useMemo(
    () => (sel ? d.cells.find((c) => c.corridor_dir === sel.dir && c.km_index === sel.km) ?? null : null),
    [sel, d.cells],
  )

  const run = async (id: ScenarioId) => {
    await api.runScenario(id)
    if (id === 'DENSE_FOG_KARNAL' || id === 'FOG_EXPANSION') setSel({ dir: 'NH44#NB', km: 30 })
    if (id === 'BASTARA_TOLL_NORMAL') setSel({ dir: 'NH44#NB', km: 15 })
    if (id === 'SINGLE_LANE_CRASH') setSel({ dir: 'NH44#NB', km: 40 })
    if (id === 'DEAD_STOP_JAM') setSel({ dir: 'NH44#NB', km: 46 })
    if (id === 'FOG_CLEARANCE') setSel(null)
    d.refresh()
    if (d.health && d.health.transport !== 'LOCAL') {
      clearTimeout(followUpRef.current)
      followUpRef.current = setTimeout(d.refresh, 1500)
    }
  }
  const reset = async () => {
    clearTimeout(followUpRef.current)
    await api.reset()
    setSel(null)
    d.refresh()
  }

  return (
      <div className="mx-auto flex min-h-full max-w-[1600px] flex-col gap-4 p-4">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold tracking-tight">
              FogWatch <span className="text-fogred">NH-44</span>
            </h1>
            <p className="text-xs text-fog-500">Panipat North (Babarpur) → Pipli Chowk (Kurukshetra) · 60 km · 1-km cells</p>
          </div>
          <HealthBadge health={d.health} error={d.error} degraded={d.degraded} />
        </header>

        {(d.error || d.isOffline) && d.lastUpdated !== null && (
          <div
            role="alert"
            data-testid="stale-banner"
            className="rounded-md border border-amber/40 bg-amber/10 px-3 py-2 text-xs text-amber"
          >
            {d.isOffline ? 'Browser offline' : d.degraded ? 'Partial API outage' : 'Connection lost'} — showing cached
            data from {formatAge(d.lastUpdated, now)} ({d.error ?? 'retrying'}).
          </div>
        )}

        <KpiCards summary={d.summary} />

        <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[1fr_360px]">
          <div className="flex min-h-[520px] flex-col gap-2">
            <div className="min-h-0 flex-1 overflow-hidden rounded-lg border border-line">
              <CorridorMap cells={d.cells} vehicles={d.vehicles}
                corridors={d.corridors} alerts={d.alerts} selected={sel}
                onSelect={(dir, km) => setSel({ dir, km })} />
            </div>
            <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-fog-300">
              {Object.entries(CLASS_STYLE).map(([k, v]) => (
                <li key={k} className="flex items-center gap-1.5">
                  <span
                    className="inline-block h-1.5 w-4 rounded"
                    style={
                      k === 'TOLL_NORMAL'
                        ? { backgroundImage: `repeating-linear-gradient(90deg, ${v.color} 0 4px, transparent 4px 7px)` }
                        : k === 'CONFIRMED_FOG'
                          ? { background: v.color, boxShadow: '0 0 8px rgba(255, 90, 78, 0.8)' }
                          : { background: v.color }
                    }
                  />
                  {v.label}
                </li>
              ))}
              <li className="flex items-center gap-1.5 text-fog-500">
                <span className="inline-block h-1.5 w-4 rounded" style={{ background: NO_DATA_COLOR }} />
                No data
              </li>
              <li className="flex items-center gap-1.5 text-amber">
                <span className="legend-alert-dot" />
                Alerted vehicle
              </li>
              <li className="flex items-center gap-1.5 text-fog-300">
                <span className="inline-block h-2 w-2 rounded-full bg-fog-100" />
                Moving / <span className="inline-block h-2 w-2 rounded-full bg-fog-500" /> parked
              </li>
              <li className="text-fog-500">West line = NB (↑ Kurukshetra), east line = SB (↓ Panipat) · moving dashes = traffic flow speed</li>
            </ul>
          </div>
          <div className="flex flex-col gap-4">
            <ScenarioDeck onRun={run} onReset={reset} />
            <CellInspectorPanel cell={selectedCell} selected={sel} onSelectCell={(dir, km) => setSel({ dir, km })} />
          </div>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <AlertFeedPanel alerts={d.alerts} />
          <CorridorList corridors={d.corridors} onSelect={(dir, km) => setSel({ dir, km })} />
        </div>
      </div>
  )
}
