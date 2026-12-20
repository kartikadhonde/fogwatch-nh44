import type { Alert, Corridor, Vehicle } from './types'

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export interface AlertBeam {
  id: string
  dir: 'NB' | 'SB'
  vKm: number
  targetKm: number
}

export interface ActiveAlertState {
  alertedIds: Set<string>
  latestByVehicle: Map<string, Alert>
  beams: AlertBeam[]
}

/**
 * Filter alerts to currently CONFIRMED_FOG corridors and currently reporting vehicles
 * traveling in the same direction, so cleared fog or vanished cars do not keep stale
 * warning beacons/beams on the map.
 */
export function computeActiveAlerted(
  alerts: Alert[],
  corridors: Corridor[],
  vehicles: Vehicle[],
): ActiveAlertState {
  const activeCorridorIds = new Set(
    corridors.filter((c) => c.status === 'CONFIRMED_FOG').map((c) => c.corridor_id),
  )
  const vehById = new Map(vehicles.map((v) => [v.vehicle_id, v]))
  const latestByVehicle = new Map<string, Alert>()

  for (const a of alerts) {
    if (corridors.length > 0 && !activeCorridorIds.has(a.corridor_id)) continue
    const veh = vehById.get(a.vehicle_id)
    if (vehicles.length > 0) {
      if (!veh || veh.corridor_dir !== a.corridor_dir) continue
    }
    const prev = latestByVehicle.get(a.vehicle_id)
    if (!prev || a.sent_ms > prev.sent_ms) latestByVehicle.set(a.vehicle_id, a)
  }

  const alertedIds = new Set<string>()
  const beams: AlertBeam[] = []
  for (const [vid, a] of latestByVehicle) {
    alertedIds.add(vid)
    const veh = vehById.get(vid)
    if (!veh) continue
    const isNB = a.corridor_dir.endsWith('NB')
    const targetKm = isNB ? a.fog_start_km : a.fog_end_km + 1
    if ((isNB && veh.exact_km >= targetKm) || (!isNB && veh.exact_km <= targetKm)) continue
    beams.push({
      id: `${vid}-${a.alert_id}`,
      dir: isNB ? 'NB' : 'SB',
      vKm: veh.exact_km,
      targetKm,
    })
  }

  return { alertedIds, latestByVehicle, beams }
}
