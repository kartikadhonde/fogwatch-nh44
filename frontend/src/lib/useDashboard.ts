import { useCallback, useEffect, useState } from 'react'
import { api } from './apiClient'
import type { Alert, Cell, Corridor, Health, Summary, Vehicle } from './types'

export interface DashboardData {
  health: Health | null; cells: Cell[]; corridors: Corridor[]; vehicles: Vehicle[]
  alerts: Alert[]; summary: Summary | null; error: string | null; lastUpdated: number | null
}

const EMPTY: DashboardData = {
  health: null, cells: [], corridors: [], vehicles: [], alerts: [], summary: null, error: null, lastUpdated: null,
}
const POLL_MS = Number(import.meta.env.VITE_POLL_INTERVAL_MS ?? 3000) || 3000

export function useDashboard() {
  const [data, setData] = useState<DashboardData>(EMPTY)
  const [tick, setTick] = useState(0)
  const refresh = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    const ctrl = new AbortController()
    const load = async () => {
      try {
        const s = ctrl.signal
        const [health, cells, corridors, vehicles, alerts, summary] = await Promise.all([
          api.health(s), api.cells(s), api.corridors(s), api.vehicles(s), api.alerts(s), api.summary(s),
        ])
        setData({
          health, cells: cells.cells, corridors: corridors.corridors, vehicles: vehicles.vehicles,
          alerts: alerts.alerts, summary, error: null, lastUpdated: Date.now(),
        })
      } catch (e) {
        if (ctrl.signal.aborted) return
        setData((d) => ({ ...d, health: null, error: e instanceof Error ? e.message : String(e) }))
      }
    }
    // Chain the next poll after the current one finishes: a slow network can never stack
    // overlapping requests, and an older response can never overwrite a newer one.
    let timer: ReturnType<typeof setTimeout> | undefined
    const loop = async () => {
      await load()
      if (!ctrl.signal.aborted) timer = setTimeout(loop, POLL_MS)
    }
    loop()
    return () => {
      ctrl.abort()
      clearTimeout(timer)
    }
  }, [tick])

  return { ...data, refresh }
}
