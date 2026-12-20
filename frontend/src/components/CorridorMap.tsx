import { useEffect, useMemo, useRef, useState } from 'react'
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import { ANCHORS, TOTAL_KM, cellPath, chainageToLatLng, laneLatLng, metersPerPx, spanPath, vehicleLatLng } from '../lib/geo'
import { computeActiveAlerted, escapeHtml } from '../lib/mapHelpers'
import { CLASS_STYLE, NO_DATA_COLOR } from '../lib/style'
import type { Alert, Cell, Classification, Corridor, Vehicle } from '../lib/types'

interface Props {
  cells: Cell[]
  vehicles: Vehicle[]
  alertedIds?: Set<string>
  corridors?: Corridor[]
  alerts?: Alert[]
  selected: { dir: string; km: number } | null
  onSelect: (dir: string, km: number) => void
}

const EMPTY_IDS = new Set<string>()

const DEFAULT_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const DEFAULT_TILE_ATTR = '&copy; OpenStreetMap contributors'
const TILE_URL = (import.meta.env.VITE_TILE_URL as string | undefined)?.trim() || DEFAULT_TILE_URL
const TILE_ATTR = (import.meta.env.VITE_TILE_ATTRIBUTION as string | undefined)?.trim() || DEFAULT_TILE_ATTR
const CORRIDOR_BOUNDS = L.latLngBounds([chainageToLatLng(0), chainageToLatLng(Math.min(60, TOTAL_KM))])

function ZoomWatcher({ onZoom }: { onZoom: (zoom: number) => void }) {
  useMapEvents({
    zoomend: (e) => onZoom(e.target.getZoom()),
  })
  return null
}

function FitBoundsControl() {
  const map = useMap()
  const didFit = useRef(false)
  useEffect(() => {
    if (!didFit.current) {
      didFit.current = true
      map.fitBounds(CORRIDOR_BOUNDS, { padding: [24, 24] })
    }
  }, [map])
  return (
    <button
      type="button"
      onClick={() => map.fitBounds(CORRIDOR_BOUNDS, { padding: [24, 24] })}
      className="absolute right-2 top-2 z-[500] rounded border border-line bg-panel/90 px-2 py-1 text-[11px] font-medium text-fog-300 hover:text-fog-100"
    >
      Fit NH-44
    </button>
  )
}

const labelIcon = (text: string) =>
  L.divIcon({
    className: 'veh-icon',
    html: `<div style="transform:translate(10px,-50%);white-space:nowrap;font:500 11px 'IBM Plex Sans',sans-serif;color:#9fb0c0;text-shadow:0 0 3px #0b1016">${escapeHtml(text)}</div>`,
    iconSize: [0, 0],
  })

const dirChipIcon = (text: string, align: 'left' | 'right') =>
  L.divIcon({
    className: 'veh-icon',
    html: `<div style="transform:translate(${align === 'left' ? '-110%' : '12%'},-50%);white-space:nowrap;padding:1px 5px;border-radius:9999px;background:rgba(18,26,35,0.85);border:1px solid #2a3a4a;font:600 9px 'IBM Plex Mono',monospace;color:#9fb0c0;letter-spacing:0.03em">${escapeHtml(text)}</div>`,
    iconSize: [0, 0],
  })

const ALERT_BEACON_ICON = L.divIcon({
  className: 'veh-icon',
  html: `<div class="alert-beacon"></div>`,
  iconSize: [0, 0],
})

const DIR_CHIP_NB = dirChipIcon('↑ NB', 'left')
const DIR_CHIP_SB = dirChipIcon('SB ↓', 'right')
const DISPLAY_ANCHORS = [ANCHORS[0], ANCHORS[2], ANCHORS[3], ANCHORS[4], ANCHORS[ANCHORS.length - 1]].map((a) => ({
  ...a,
  icon: labelIcon(a.name),
}))

const fogBadgeIcon = (corridor: Corridor) => {
  const isNB = corridor.corridor_dir.endsWith('NB')
  const isDense = corridor.severity === 'DENSE'
  const tx = isNB ? '-108%' : '8%'
  const bg = isDense ? 'rgba(62,15,15,0.92)' : 'rgba(62,38,10,0.92)'
  const border = isDense ? '#ff5a4e' : '#f5a524'
  const fg = isDense ? '#ffb4ae' : '#fcd38d'
  const dir = isNB ? 'NB' : 'SB'
  const text = `${corridor.severity} FOG · ${dir} ${corridor.start_km}–${corridor.end_km + 1} · ${Math.round(corridor.avg_speed_kmh)} km/h`
  return L.divIcon({
    className: 'veh-icon',
    html: `<div style="transform:translate(${tx},-50%);white-space:nowrap;padding:2px 7px;border-radius:9999px;background:${bg};border:1px solid ${border};box-shadow:0 0 12px ${isDense ? 'rgba(255,90,78,0.45)' : 'rgba(245,165,36,0.35)'};font:600 10px 'IBM Plex Mono',monospace;color:${fg};letter-spacing:0.02em">${escapeHtml(text)}</div>`,
    iconSize: [0, 0],
  })
}

function flowSpeedClass(cls: Classification): string {
  if (cls === 'CLEAR') return 'flow-fast'
  if (cls === 'TOLL_NORMAL' || cls === 'INCIDENT_ONE_LANE') return 'flow-mid'
  return 'flow-slow'
}

export function CorridorMap({ cells, vehicles, alertedIds = EMPTY_IDS, corridors = [], alerts = [], selected, onSelect }: Props) {
  const [tileErrors, setTileErrors] = useState(0)
  const [zoom, setZoom] = useState(11)
  const badgeCacheRef = useRef<Map<string, L.DivIcon>>(new Map())
  const mpp = metersPerPx(zoom)
  const laneOffsetM = Math.max(12, 4 * mpp)
  const vehOffsetM = Math.max(24, 9 * mpp)
  const badgeOffsetM = Math.max(48, 16 * mpp)
  const dirChipOffsetM = Math.max(42, 13 * mpp)
  const tilesFailed = tileErrors >= 3

  const byKey = useMemo(() => new Map(cells.map((c) => [`${c.corridor_dir}|${c.km_index}`, c])), [cells])
  const cellPaths = useMemo(() => {
    const out = new Map<string, [number, number][]>()
    for (const dir of ['NB', 'SB'] as const) {
      for (let km = 0; km < 60; km++) out.set(`${dir}-${km}`, cellPath(km, dir, laneOffsetM))
    }
    return out
  }, [laneOffsetM])

  const segments = useMemo(() => {
    const out: { dir: 'NB' | 'SB'; km: number; cell?: Cell }[] = []
    for (const dir of ['NB', 'SB'] as const)
      for (let km = 0; km < 60; km++) out.push({ dir, km, cell: byKey.get(`NH44#${dir}|${km}`) })
    return out
  }, [byKey])

  const activeCorridors = useMemo(() => corridors.filter((c) => c.status === 'CONFIRMED_FOG'), [corridors])

  const badgeIcons = useMemo(() => {
    const cache = badgeCacheRef.current
    const liveKeys = new Set<string>()
    const out = new Map<string, L.DivIcon>()
    for (const c of activeCorridors) {
      const k = `${c.corridor_id}|${c.severity}|${c.start_km}|${c.end_km}|${Math.round(c.avg_speed_kmh)}`
      liveKeys.add(k)
      let icon = cache.get(k)
      if (!icon) {
        icon = fogBadgeIcon(c)
        cache.set(k, icon)
      }
      out.set(c.corridor_id, icon)
    }
    for (const k of cache.keys()) {
      if (!liveKeys.has(k)) cache.delete(k)
    }
    return out
  }, [activeCorridors])

  const activeAlertState = useMemo(
    () => computeActiveAlerted(alerts, corridors, vehicles),
    [alerts, corridors, vehicles],
  )
  const effectiveAlertedIds = alerts.length > 0 ? activeAlertState.alertedIds : alertedIds

  const alertBeams = useMemo(
    () =>
      activeAlertState.beams.map((b) => ({
        id: b.id,
        pts:
          b.dir === 'NB'
            ? spanPath(b.vKm, b.targetKm, b.dir, vehOffsetM)
            : [...spanPath(b.targetKm, b.vKm, b.dir, vehOffsetM)].reverse(),
      })),
    [activeAlertState.beams, vehOffsetM],
  )

  return (
    <div className="relative h-full w-full" aria-label="NH-44 fog monitoring map">
      <MapContainer center={chainageToLatLng(30)} zoom={11} className="h-full w-full rounded-lg" zoomControl attributionControl>
        <ZoomWatcher onZoom={setZoom} />
        <FitBoundsControl />
        <TileLayer
          url={TILE_URL}
          attribution={TILE_ATTR}
          className="dark-tiles"
          eventHandlers={{
            tileerror: () => setTileErrors((n) => Math.min(n + 1, 10)),
            tileload: () => setTileErrors((n) => (n > 0 ? n - 1 : 0)),
          }}
        />

      {/* Atmospheric haze and hazard halo underlays */}
      {segments.map(({ dir, km, cell }) => {
        if (!cell || cell.unique_vehicles <= 0) return null
        const cls = cell.classification
        if (cls === 'CLEAR' || cls === 'TOLL_NORMAL') return null
        const pos = cellPaths.get(`${dir}-${km}`)!
        const staleMul = cell.stale ? 0.45 : 1
        if (cls === 'CONFIRMED_FOG') {
          return (
            <Polyline key={`halo-${dir}-${km}`} positions={pos} interactive={false}
              pathOptions={{ color: '#ff5a4e', weight: 22, opacity: 0.35 * staleMul, lineCap: 'round', className: cell.stale ? undefined : 'fog-halo' }} />
          )
        }
        if (cls === 'SUSPECT_FOG') {
          return (
            <Polyline key={`halo-${dir}-${km}`} positions={pos} interactive={false}
              pathOptions={{ color: '#ff9b8f', weight: 15, opacity: 0.24 * staleMul, lineCap: 'round', className: cell.stale ? undefined : 'fog-suspect-halo' }} />
          )
        }
        return (
          <Polyline key={`halo-${dir}-${km}`} positions={pos} interactive={false}
            pathOptions={{ color: (CLASS_STYLE[cls] ?? { color: NO_DATA_COLOR }).color, weight: 14, opacity: 0.2 * staleMul, lineCap: 'round' }} />
        )
      })}

      {/* Core clickable corridor segments */}
      {segments.map(({ dir, km, cell }) => {
        const st = cell && cell.unique_vehicles > 0 ? CLASS_STYLE[cell.classification] ?? { color: NO_DATA_COLOR, label: cell.classification, dash: undefined } : null
        const isSel = selected?.dir === `NH44#${dir}` && selected.km === km
        const fog = cell?.classification === 'CONFIRMED_FOG' && !cell.stale
        const pos = cellPaths.get(`${dir}-${km}`)!
        return (
          <Polyline
            key={`${dir}-${km}`}
            positions={pos}
            pathOptions={{
              color: isSel ? '#ffffff' : st?.color ?? NO_DATA_COLOR,
              weight: isSel ? 9 : fog ? 7 : 6,
              opacity: st ? (cell?.stale ? 0.45 : 0.95) : 0.6,
              dashArray: st?.dash ?? (cell?.stale ? '3 5' : undefined),
              lineCap: 'butt',
              className: fog ? 'fog-stroke fog-pulse' : 'fog-stroke',
            }}
            eventHandlers={{ click: () => onSelect(`NH44#${dir}`, km) }}
          >
            <Tooltip sticky>
              {dir} km {km}–{km + 1} · {st ? `${st.label}${cell?.stale ? ' (stale)' : ''} · ${Math.round(cell!.mean_speed_kmh)} km/h · score ${cell!.fog_score.toFixed(2)}` : 'no data'}
            </Tooltip>
          </Polyline>
        )
      })}

      {/* Animated drifting mist and directional traffic flow overlays */}
      {segments.map(({ dir, km, cell }) => {
        if (!cell || cell.unique_vehicles <= 0 || cell.stale) return null
        const pos = cellPaths.get(`${dir}-${km}`)!
        const dirClass = dir === 'NB' ? 'flow-nb' : 'flow-sb'
        const speedClass = flowSpeedClass(cell.classification)
        const isFog = cell.classification === 'CONFIRMED_FOG'
        return (
          <Polyline
            key={`flow-${dir}-${km}`}
            positions={pos}
            interactive={false}
            pathOptions={{
              color: isFog ? '#ffd6d2' : '#ffffff',
              weight: isFog ? 2.5 : 1.75,
              opacity: isFog ? 0.65 : 0.42,
              dashArray: isFog ? '4 10' : '5 9',
              lineCap: 'round',
              className: isFog ? `${dirClass} ${speedClass} fog-mist` : `${dirClass} ${speedClass}`,
            }}
          />
        )
      })}

      {/* Upstream warning beams connecting alerted vehicles to the fog edge */}
      {alertBeams.map((b) => (
        <Polyline
          key={b.id}
          positions={b.pts}
          interactive={false}
          pathOptions={{
            color: '#f5a524',
            weight: 2,
            opacity: 0.72,
            dashArray: '4 8',
            lineCap: 'round',
            className: 'alert-beam',
          }}
        />
      ))}

      {/* Active fog corridor floating badges */}
      {activeCorridors.map((c) => {
        const midKm = (c.start_km + c.end_km + 1) / 2
        const icon = badgeIcons.get(c.corridor_id)
        if (!icon) return null
        return (
          <Marker
            key={`badge-${c.corridor_id}`}
            position={laneLatLng(midKm, c.corridor_dir, badgeOffsetM)}
            icon={icon}
            interactive={false}
          />
        )
      })}

      {/* Direction markers on each end of the corridor */}
      <Marker position={laneLatLng(3, 'NB', dirChipOffsetM)} icon={DIR_CHIP_NB} interactive={false} />
      <Marker position={laneLatLng(3, 'SB', dirChipOffsetM)} icon={DIR_CHIP_SB} interactive={false} />
      <Marker position={laneLatLng(57, 'NB', dirChipOffsetM)} icon={DIR_CHIP_NB} interactive={false} />
      <Marker position={laneLatLng(57, 'SB', dirChipOffsetM)} icon={DIR_CHIP_SB} interactive={false} />

      {/* Pulsing radar rings for alerted vehicles */}
      {vehicles.filter((v) => effectiveAlertedIds.has(v.vehicle_id)).map((v) => (
        <Marker
          key={`beacon-${v.vehicle_id}`}
          position={vehicleLatLng(v.exact_km, v.corridor_dir, vehOffsetM)}
          icon={ALERT_BEACON_ICON}
          interactive={false}
        />
      ))}

      {/* Vehicle dots */}
      {vehicles.map((v) => {
        const alerted = effectiveAlertedIds.has(v.vehicle_id)
        const parked = v.speed_kmh < 15
        const a = activeAlertState.latestByVehicle.get(v.vehicle_id)
        return (
          <CircleMarker
            key={v.vehicle_id}
            center={vehicleLatLng(v.exact_km, v.corridor_dir, vehOffsetM)}
            radius={alerted ? 4.5 : 2.25}
            pathOptions={{
              color: alerted ? '#f5a524' : parked ? '#66788a' : '#e6edf3',
              fillColor: alerted ? '#f5a524' : parked ? '#66788a' : '#e6edf3',
              fillOpacity: alerted ? 0.95 : 0.65,
              weight: alerted ? 1.5 : 1,
            }}
          >
            <Tooltip>
              {v.vehicle_id} · km {v.exact_km.toFixed(1)} · {Math.round(v.speed_kmh)} km/h
              {a ? ` · alerted (${a.distance_km.toFixed(1)} km to fog, ETA ${a.eta_min.toFixed(1)} min)` : alerted ? ' · alerted' : parked ? ' · parked/slow' : ''}
            </Tooltip>
          </CircleMarker>
        )
      })}

      {DISPLAY_ANCHORS.map((a) => (
        <Marker key={a.name} position={[a.lat, a.lon]} icon={a.icon} interactive={false} />
      ))}
      </MapContainer>
      {tilesFailed && (
        <div
          role="status"
          className="pointer-events-none absolute bottom-2 left-2 z-[500] rounded border border-line bg-panel/90 px-2 py-1 text-[11px] text-fog-300"
        >
          Base map tiles offline — corridor overlay active
        </div>
      )}
    </div>
  )
}
