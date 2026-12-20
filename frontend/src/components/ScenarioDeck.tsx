import { useState } from 'react'
import type { ScenarioId } from '../lib/types'

export const SCENARIOS: { id: ScenarioId; label: string; hint: string; tone: string }[] = [
  { id: 'NORMAL_FLOW', label: 'Normal Flow (full corridor)', hint: '90 km/h both ways, all 60 km', tone: 'clear' },
  { id: 'BASTARA_TOLL_NORMAL', label: 'Bastara Toll Normal', hint: 'km 15 at 19 km/h, must not alert', tone: 'cyan' },
  { id: 'SINGLE_LANE_CRASH', label: 'Single-Lane Crash', hint: 'NB km 40 at 6 km/h, SB fast', tone: 'amber' },
  { id: 'DEAD_STOP_JAM', label: 'Dead-Stop Jam', hint: 'km 45–48 stop-and-go both ways', tone: 'violet' },
  { id: 'DENSE_FOG_KARNAL', label: 'Simulate Dense Fog (Karnal)', hint: 'km 28–35 crawl at 24 km/h', tone: 'fogred' },
  { id: 'FOG_EXPANSION', label: 'Fog Expansion (km 26–36)', hint: 'Same corridor ID, new drivers only', tone: 'fogred' },
  { id: 'FOG_CLEARANCE', label: 'Fog Clearance', hint: 'Speeds recover, corridor clears', tone: 'clear' },
]

const TONE: Record<string, string> = {
  clear: 'hover:border-clear/60', cyan: 'hover:border-cyan/60', amber: 'hover:border-amber/60',
  violet: 'hover:border-violet/60', fogred: 'hover:border-fogred/60',
}

interface Props { onRun: (id: ScenarioId) => Promise<void>; onReset: () => Promise<void> }

export function ScenarioDeck({ onRun, onReset }: Props) {
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; isError: boolean } | null>(null)

  const wrap = (key: string, fn: () => Promise<void>, ok: string) => async () => {
    setBusy(key)
    setMsg(null)
    try {
      await fn()
      setMsg({ text: ok, isError: false })
    } catch (e) {
      setMsg({ text: `Failed: ${e instanceof Error ? e.message : String(e)}`, isError: true })
    } finally {
      setBusy(null)
    }
  }

  return (
    <section className="rounded-lg border border-line bg-panel p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold">Scenario deck</h2>
        <button
          onClick={wrap('reset', onReset, 'State reset')}
          disabled={!!busy}
          className="rounded border border-line px-2 py-1 text-xs text-fog-300 hover:text-fog-100 disabled:opacity-50"
        >
          Reset
        </button>
      </div>
      <div className="grid gap-2">
        {SCENARIOS.map((s) => (
          <button
            key={s.id}
            onClick={wrap(s.id, () => onRun(s.id), `Ran ${s.label}`)}
            disabled={!!busy}
            className={`rounded-md border border-line bg-ink/60 px-3 py-2 text-left transition-colors disabled:opacity-50 ${TONE[s.tone]}`}
          >
            <div className="text-sm font-medium">{busy === s.id ? 'Running…' : s.label}</div>
            <div className="text-xs text-fog-500">{s.hint}</div>
          </button>
        ))}
      </div>
      {msg && (
        <p
          className={`mt-2 text-xs ${msg.isError ? 'text-fogred' : 'text-fog-300'}`}
          role={msg.isError ? 'alert' : 'status'}
        >
          {msg.text}
        </p>
      )}
    </section>
  )
}
