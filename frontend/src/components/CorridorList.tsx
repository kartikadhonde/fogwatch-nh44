import { dirLabel } from '../lib/style'
import type { Corridor } from '../lib/types'

interface Props {
  corridors: Corridor[]
  onSelect?: (dir: string, km: number) => void
}

export function CorridorList({ corridors, onSelect }: Props) {
  const sorted = [...corridors].sort((a, b) => {
    const aActive = a.status === 'CONFIRMED_FOG' ? 0 : 1
    const bActive = b.status === 'CONFIRMED_FOG' ? 0 : 1
    if (aActive !== bActive) return aActive - bActive
    return b.updated_ms - a.updated_ms
  })
  return (
    <section className="rounded-lg border border-line bg-panel p-4">
      <h2 className="mb-3 text-sm font-semibold">Fog corridors</h2>
      {sorted.length === 0 ? (
        <p className="text-sm text-fog-500">No corridors. A corridor needs 3+ contiguous cells scoring ≥ 0.72.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[460px] text-left text-xs">
            <thead className="text-fog-500">
              <tr>
                <th className="pb-1 font-medium">ID</th>
                <th className="font-medium">Dir</th>
                <th className="font-medium">km</th>
                <th className="font-medium">Severity</th>
                <th className="font-medium">Conf.</th>
                <th className="font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {sorted.map((c) => {
                const midKm = Math.floor((c.start_km + c.end_km) / 2)
                const partial = c.reporting_cell_count !== undefined && c.reporting_cell_count < c.cell_count
                return (
                  <tr
                    key={c.corridor_id}
                    className={`border-t border-line ${onSelect ? 'cursor-pointer hover:bg-ink/50' : ''}`}
                    tabIndex={onSelect ? 0 : undefined}
                    onClick={onSelect ? () => onSelect(c.corridor_dir, midKm) : undefined}
                    onKeyDown={
                      onSelect
                        ? (e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              onSelect(c.corridor_dir, midKm)
                            }
                          }
                        : undefined
                    }
                  >
                    <td className="py-1.5 pr-2">{c.corridor_id}</td>
                    <td>{dirLabel(c.corridor_dir)}</td>
                    <td>
                      {c.start_km}–{c.end_km + 1}
                      {partial && (
                        <span className="ml-1 text-[10px] text-fog-500">
                          ({c.reporting_cell_count}/{c.cell_count})
                        </span>
                      )}
                    </td>
                    <td className={c.severity === 'DENSE' ? 'text-fogred' : 'text-amber'}>{c.severity}</td>
                    <td>{c.confidence.toFixed(2)}</td>
                    <td className={c.status === 'CONFIRMED_FOG' ? 'text-fogred' : 'text-clear'}>
                      {c.status}
                      {c.status === 'CLEARED' && c.cleared_reason === 'SIGNAL_LOST' && (
                        <span className="ml-1 text-[10px] text-amber">(signal lost)</span>
                      )}
                      {c.status === 'CLEARED' && c.cleared_reason === 'MERGED' && (
                        <span className="ml-1 text-[10px] text-fog-500">(merged)</span>
                      )}
                      {c.status === 'CLEARED' && c.cleared_reason === 'RECOVERED' && (
                        <span className="ml-1 text-[10px] text-clear/80">(recovered)</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
