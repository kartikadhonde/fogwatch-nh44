import anchorsDoc from '../data/nh44_anchors.json'

type LL = [number, number]
const R = 6371.0088
const anchors: LL[] = anchorsDoc.anchors.map((a) => [a.lat, a.lon])

function hav(a: LL, b: LL): number {
  const toR = Math.PI / 180
  const dLat = (b[0] - a[0]) * toR, dLon = (b[1] - a[1]) * toR
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * toR) * Math.cos(b[0] * toR) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(h))
}

const segLen = anchors.slice(1).map((p, i) => hav(anchors[i], p))
export const TOTAL_KM = segLen.reduce((s, x) => s + x, 0)
export const ANCHORS = anchorsDoc.anchors

export function chainageToLatLng(km: number): LL {
  let rem = Math.max(0, Math.min(TOTAL_KM, km))
  for (let i = 0; i < segLen.length; i++) {
    if (rem <= segLen[i] || i === segLen.length - 1) {
      const t = segLen[i] ? rem / segLen[i] : 0
      const [a, b] = [anchors[i], anchors[i + 1]]
      return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
    }
    rem -= segLen[i]
  }
  return anchors[anchors.length - 1]
}

/** Polyline for one 1-km cell, nudged sideways so NB and SB carriageways render apart. */
export function cellPath(km: number, dir: 'NB' | 'SB'): LL[] {
  const off = dir === 'NB' ? 0.0016 : -0.0016
  const pts: LL[] = []
  for (let s = 0; s <= 4; s++) {
    const [lat, lon] = chainageToLatLng(km + s / 4)
    pts.push([lat, lon + off])
  }
  return pts
}

export function vehicleLatLng(km: number, dir: string): LL {
  const [lat, lon] = chainageToLatLng(km)
  return [lat, lon + (dir.endsWith('NB') ? 0.0042 : -0.0042)]
}
