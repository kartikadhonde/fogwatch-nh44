import { useMemo, useState } from 'react'
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import { ANCHORS, cellPath, chainageToLatLng, metersPerPx, vehicleLatLng } from '../lib/geo'
import { CLASS_STYLE, NO_DATA_COLOR } from '../lib/style'
import type { Cell, Vehicle } from '../lib/types'

interface Props {
  cells: Cell[]; vehicles: Vehicle[]; alertedIds: Set<string>
  selected: { dir: string; km: number } | null
  onSelect: (dir: string, km: number) => void
}

function ZoomWatcher({ onZoom }: { onZoom: (zoom: number) => void }) {
  useMapEvents({
    zoomend: (e) => onZoom(e.target.getZoom()),
  })
  return null
}

const labelIcon = (text: string) =>
  L.divIcon({
    className: 'veh-icon',
    html: `<div style="transform:translate(10px,-50%);white-space:nowrap;font:500 11px 'IBM Plex Sans',sans-serif;color:#9fb0c0;text-shadow:0 0 3px #0b1016">${text}</div>`,
    iconSize: [0, 0],
  })

export function CorridorMap({ cells, vehicles, alertedIds, selected, onSelect }: Props) {
  const [tilesFailed, setTilesFailed] = useState(false)
  const [zoom, setZoom] = useState(11)
  const mpp = metersPerPx(zoom)
  const laneOffsetM = Math.max(12, 4 * mpp)
  const vehOffsetM = Math.max(24, 9 * mpp)
  const byKey = useMemo(() => new Map(cells.map((c) => [`${c.corridor_dir}|${c.km_index}`, c])), [cells])
  const segments = useMemo(() => {
    const out: { dir: 'NB' | 'SB'; km: number; cell?: Cell }[] = []
    for (const dir of ['NB', 'SB'] as const)
      for (let km = 0; km < 60; km++) out.push({ dir, km, cell: byKey.get(`NH44#${dir}|${km}`) })
    return out
  }, [byKey])

  return (
    <div className="relative h-full w-full">
      <MapContainer center={chainageToLatLng(30)} zoom={11} className="h-full w-full rounded-lg" zoomControl attributionControl>
        <ZoomWatcher onZoom={setZoom} />
        <TileLayer
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; OpenStreetMap contributors'
          className="dark-tiles"
          eventHandlers={{ tileerror: () => setTilesFailed(true), tileload: () => setTilesFailed(false) }}
        />
      {segments.map(({ dir, km, cell }) => {
        const st = cell && cell.unique_vehicles > 0 ? CLASS_STYLE[cell.classification] : null
        const isSel = selected?.dir === `NH44#${dir}` && selected.km === km
        const fog = cell?.classification === 'CONFIRMED_FOG'
        return (
          <Polyline
            key={`${dir}-${km}`}
            positions={cellPath(km, dir, laneOffsetM)}
            pathOptions={{
              color: isSel ? '#ffffff' : st?.color ?? NO_DATA_COLOR,
              weight: isSel ? 9 : fog ? 8 : 6,
              opacity: st ? 0.95 : 0.6,
              dashArray: st?.dash,
              lineCap: 'butt',
              className: fog ? 'fog-pulse' : undefined,
            }}
            eventHandlers={{ click: () => onSelect(`NH44#${dir}`, km) }}
          >
            <Tooltip sticky>
              {dir} km {km}–{km + 1} · {st ? `${st.label} · score ${cell!.fog_score.toFixed(2)}` : 'no data'}
            </Tooltip>
          </Polyline>
        )
      })}
      {vehicles.map((v) => {
        const alerted = alertedIds.has(v.vehicle_id)
        const parked = v.speed_kmh < 15
        return (
          <CircleMarker
            key={v.vehicle_id}
            center={vehicleLatLng(v.exact_km, v.corridor_dir, vehOffsetM)}
            radius={alerted ? 4 : 2}
            pathOptions={{
              color: alerted ? '#f5a524' : parked ? '#66788a' : '#e6edf3',
              fillColor: alerted ? '#f5a524' : parked ? '#66788a' : '#e6edf3',
              fillOpacity: alerted ? 0.9 : 0.6, weight: 1,
            }}
          >
            <Tooltip>
              {v.vehicle_id} · km {v.exact_km.toFixed(1)} · {Math.round(v.speed_kmh)} km/h{alerted ? ' · alerted' : ''}
            </Tooltip>
          </CircleMarker>
        )
      })}
      {[ANCHORS[0], ANCHORS[2], ANCHORS[3], ANCHORS[4], ANCHORS[ANCHORS.length - 1]].map((a) => (
        <Marker key={a.name} position={[a.lat, a.lon]} icon={labelIcon(a.name)} interactive={false} />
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
