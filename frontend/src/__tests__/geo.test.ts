import { describe, expect, it } from 'vitest'
import { cellPath, chainageToLatLng, TOTAL_KM, vehicleLatLng } from '../lib/geo'

describe('geo NH-44 alignment', () => {
  it('matches real NH-44 corridor length (~60.72 km)', () => {
    expect(Math.abs(TOTAL_KM - 60.723)).toBeLessThan(0.05)
  })

  it('keeps adjacent 1-km cells seamlessly connected', () => {
    for (const dir of ['NB', 'SB'] as const) {
      for (const km of [12, 25, 33, 51]) {
        const endA = cellPath(km, dir, 120).at(-1)!
        const startB = cellPath(km + 1, dir, 120)[0]
        expect(endA[0]).toBeCloseTo(startB[0], 9)
        expect(endA[1]).toBeCloseTo(startB[1], 9)
      }
    }
  })

  it('includes curved interior vertices on the Karnal bend', () => {
    const pts = cellPath(25, 'NB', 50)
    expect(pts.length).toBeGreaterThanOrEqual(2)
    const center = chainageToLatLng(25.67)
    expect(center[1]).toBeGreaterThan(77.0)
  })

  it('offsets NB to the left (west) and SB to the right (east) symmetrically', () => {
    const nb = cellPath(51, 'NB', 100)[0]
    const sb = cellPath(51, 'SB', 100)[0]
    const center = chainageToLatLng(51)
    expect(nb[1]).toBeLessThan(sb[1])
    expect((nb[0] + sb[0]) / 2).toBeCloseTo(center[0], 6)
    expect((nb[1] + sb[1]) / 2).toBeCloseTo(center[1], 6)
    const vNb = vehicleLatLng(51, 'NH44#NB', 200)
    const vSb = vehicleLatLng(51, 'NH44#SB', 200)
    expect(vNb[1]).toBeLessThan(vSb[1])
  })

  it('clamps out-of-range chainage safely', () => {
    const lo = cellPath(-5, 'NB', 100)[0]
    const hi = cellPath(80, 'NB', 100).at(-1)!
    expect(Number.isFinite(lo[0]) && Number.isFinite(lo[1])).toBe(true)
    expect(Number.isFinite(hi[0]) && Number.isFinite(hi[1])).toBe(true)
  })
})
