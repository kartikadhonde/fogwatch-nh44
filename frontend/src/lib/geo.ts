import anchorsDoc from '../data/nh44_anchors.json'

type LL = [number, number]
type Vec2 = [number, number]

const R = 6371.0088
const M_PER_DEG_LAT = (R * 1000 * Math.PI) / 180
const MID_LAT_RAD = (29.7 * Math.PI) / 180

const docWithPoly = anchorsDoc as typeof anchorsDoc & { polyline?: LL[] }
const centerline: LL[] =
  docWithPoly.polyline && docWithPoly.polyline.length >= 2
    ? docWithPoly.polyline.map(([lat, lon]) => [lat, lon])
    : anchorsDoc.anchors.map((a) => [a.lat, a.lon])

function hav(a: LL, b: LL): number {
  const toR = Math.PI / 180
  const dLat = (b[0] - a[0]) * toR
  const dLon = (b[1] - a[1]) * toR
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * toR) * Math.cos(b[0] * toR) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(Math.min(1, Math.max(0, h))))
}

const segLen = centerline.slice(1).map((p, i) => hav(centerline[i], p))
const cumKm: number[] = [0]
for (const len of segLen) cumKm.push(cumKm[cumKm.length - 1] + len)

export const TOTAL_KM = cumKm[cumKm.length - 1]
export const ANCHORS = anchorsDoc.anchors

function segLeftNormal(a: LL, b: LL): Vec2 {
  const mPerDegLon = Math.cos(((a[0] + b[0]) / 2) * (Math.PI / 180)) * M_PER_DEG_LAT
  const dx = (b[1] - a[1]) * mPerDegLon
  const dy = (b[0] - a[0]) * M_PER_DEG_LAT
  const len = Math.hypot(dx, dy)
  if (!len) return [-1, 0]
  // Left-hand normal of NB tangent (west side in India left-hand traffic)
  return [-dy / len, dx / len]
}

const segNormals: Vec2[] = centerline.slice(1).map((p, i) => segLeftNormal(centerline[i], p))
const vertexNormals: Vec2[] = centerline.map((_, i) => {
  if (i === 0) return segNormals[0]
  if (i === centerline.length - 1) return segNormals[segNormals.length - 1]
  const sx = segNormals[i - 1][0] + segNormals[i][0]
  const sy = segNormals[i - 1][1] + segNormals[i][1]
  const len = Math.hypot(sx, sy)
  return len ? [sx / len, sy / len] : segNormals[i]
})

function sampleWithNormal(km: number): { pt: LL; n: Vec2 } {
  const clamped = Math.max(0, Math.min(TOTAL_KM, km))
  for (let i = 0; i < segLen.length; i++) {
    if (clamped <= cumKm[i + 1] || i === segLen.length - 1) {
      const t = segLen[i] ? (clamped - cumKm[i]) / segLen[i] : 0
      const [a, b] = [centerline[i], centerline[i + 1]]
      const na = vertexNormals[i]
      const nb = vertexNormals[i + 1]
      const nx = na[0] + (nb[0] - na[0]) * t
      const ny = na[1] + (nb[1] - na[1]) * t
      const len = Math.hypot(nx, ny)
      return {
        pt: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
        n: len ? [nx / len, ny / len] : na,
      }
    }
  }
  return { pt: centerline[centerline.length - 1], n: vertexNormals[vertexNormals.length - 1] }
}

function applyOffset(pt: LL, n: Vec2, signedOffsetM: number): LL {
  const mPerDegLon = Math.cos(pt[0] * (Math.PI / 180)) * M_PER_DEG_LAT
  return [
    pt[0] + (n[1] * signedOffsetM) / M_PER_DEG_LAT,
    pt[1] + (n[0] * signedOffsetM) / mPerDegLon,
  ]
}

export function metersPerPx(zoom: number): number {
  return (156543.03392 * Math.cos(MID_LAT_RAD)) / Math.pow(2, zoom)
}

export function chainageToLatLng(km: number): LL {
  return sampleWithNormal(km).pt
}

/** Polyline spanning any [startKm, endKm] span along the NH-44 curve, offset perpendicularly. */
export function spanPath(startKm: number, endKm: number, dir: 'NB' | 'SB', offsetM = 155): LL[] {
  const lo = Math.max(0, Math.min(TOTAL_KM, Math.min(startKm, endKm)))
  const hi = Math.max(0, Math.min(TOTAL_KM, Math.max(startKm, endKm)))
  const sign = dir === 'NB' ? 1 : -1
  const start = sampleWithNormal(lo)
  const end = sampleWithNormal(hi)
  const pts: LL[] = [applyOffset(start.pt, start.n, sign * offsetM)]
  for (let i = 1; i < centerline.length - 1; i++) {
    if (cumKm[i] > lo && cumKm[i] < hi) {
      pts.push(applyOffset(centerline[i], vertexNormals[i], sign * offsetM))
    }
  }
  if (hi > lo) pts.push(applyOffset(end.pt, end.n, sign * offsetM))
  return pts
}

/** Polyline for one 1-km cell, offset perpendicularly so NB (left/west) and SB (right/east) hug the road centerline. */
export function cellPath(km: number, dir: 'NB' | 'SB', offsetM = 155): LL[] {
  return spanPath(km, km + 1, dir, offsetM)
}

export function laneLatLng(km: number, dir: string, offsetM = 155): LL {
  const sign = dir.endsWith('NB') ? 1 : -1
  const { pt, n } = sampleWithNormal(km)
  return applyOffset(pt, n, sign * offsetM)
}

export function vehicleLatLng(km: number, dir: string, offsetM = 340): LL {
  return laneLatLng(km, dir, offsetM)
}
