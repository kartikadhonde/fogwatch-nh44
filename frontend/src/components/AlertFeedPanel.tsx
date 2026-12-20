import { dirLabel } from '../lib/style'
import type { Alert } from '../lib/types'

const IST_TIME = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

export function AlertFeedPanel({ alerts }: { alerts: Alert[] }) {
  return (
    <section className="flex max-h-[420px] min-h-0 flex-col rounded-lg border border-line bg-panel p-4">
      <h2 className="mb-3 text-sm font-semibold">
        Upstream alert feed <span className="font-mono text-fog-500">({alerts.length})</span>
      </h2>
      {alerts.length === 0 ? (
        <p className="text-sm text-fog-500">No alerts dispatched. Only vehicles 2–12 min upstream of confirmed fog are warned.</p>
      ) : (
        <ul className="min-h-0 space-y-2 overflow-y-auto pr-1" aria-label="alerts">
          {alerts.map((a) => (
            <li key={a.alert_id} className="rounded-md border border-amber/25 bg-amber/5 p-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-fog-500">
                <span className="text-amber">{a.vehicle_id}</span>
                <span>{dirLabel(a.corridor_dir)} km {a.vehicle_km.toFixed(1)} @ {Math.round(a.vehicle_speed_kmh)} km/h</span>
                <span>ETA {a.eta_min.toFixed(1)} min</span>
                <span>{IST_TIME.format(new Date(a.sent_ms))} IST</span>
              </div>
              <p className="mt-1.5 text-sm text-fog-100">{a.message_en}</p>
              <p className="mt-1 text-sm text-fog-300" lang="hi">{a.message_hi}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
