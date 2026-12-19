import { dirLabel } from '../lib/style'
import type { Corridor } from '../lib/types'

export function CorridorList({ corridors }: { corridors: Corridor[] }) {
  return (
    <section className="rounded-lg border border-line bg-panel p-4">
      <h2 className="mb-3 text-sm font-semibold">Fog corridors</h2>
      {corridors.length === 0 ? (
        <p className="text-sm text-fog-500">No corridors. A corridor needs 3+ contiguous cells scoring ≥ 0.72.</p>
      ) : (
        <table className="w-full text-left text-xs">
          <thead className="text-fog-500">
            <tr><th className="pb-1 font-medium">ID</th><th className="font-medium">Dir</th><th className="font-medium">km</th>
              <th className="font-medium">Severity</th><th className="font-medium">Conf.</th><th className="font-medium">Status</th></tr>
          </thead>
          <tbody className="font-mono">
            {corridors.map((c) => (
              <tr key={c.corridor_id} className="border-t border-line">
                <td className="py-1.5 pr-2">{c.corridor_id}</td>
                <td>{dirLabel(c.corridor_dir)}</td>
                <td>{c.start_km}–{c.end_km + 1}</td>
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
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
