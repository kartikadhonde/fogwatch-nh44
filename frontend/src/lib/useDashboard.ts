import { useCallback, useEffect, useState } from 'react'
import { api } from './apiClient'
import type { Alert, Cell, Corridor, Health, Summary, Vehicle } from './types'

export interface DashboardData {
  health: Health | null; cells: Cell[]; corridors: Corridor[]; vehicles: Vehicle[]
  alerts: Alert[]; summary: Summary | null; error: string | null; lastUpdated: number | null
  degraded: boolean; isOffline: boolean
}

const EMPTY: DashboardData = {
  health: null, cells: [], corridors: [], vehicles: [], alerts: [], summary: null,
  error: null, lastUpdated: null, degraded: false, isOffline: false,
}
const POLL_MS = Math.max(500, Number(import.meta.env.VITE_POLL_INTERVAL_MS ?? 3000) || 3000)
const MAX_BACKOFF_MS = 30_000

const errMsg = (r: PromiseRejectedResult) => (r.reason instanceof Error ? r.reason.message : String(r.reason))

export function useDashboard() {
  const [data, setData] = useState<DashboardData>(() => ({
    ...EMPTY,
    isOffline: typeof navigator !== 'undefined' && navigator.onLine === false,
  }))
  const [tick, setTick] = useState(0)
  const refresh = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    const onOnline = () => {
      setData((d) => ({ ...d, isOffline: false }))
      refresh()
    }
    const onOffline = () => setData((d) => ({ ...d, isOffline: true, health: null, error: 'Browser offline' }))
    const onVisibility = () => {
      if (typeof document !== 'undefined' && !document.hidden) refresh()
    }
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [refresh])

  useEffect(() => {
    const ctrl = new AbortController()
    let failures = 0
    let timer: ReturnType<typeof setTimeout> | undefined

    const load = async (): Promise<boolean | 'paused'> => {
      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        setData((d) => (d.isOffline ? d : { ...d, isOffline: true, health: null, error: 'Browser offline' }))
        return 'paused'
      }
      if (typeof document !== 'undefined' && document.hidden) {
        return 'paused'
      }
      const s = ctrl.signal
      const results = await Promise.allSettled([
        api.health(s), api.cells(s), api.corridors(s), api.vehicles(s), api.alerts(s), api.summary(s),
      ])
      if (ctrl.signal.aborted) return false
      const [h, c, co, v, a, sm] = results
      const rejected = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected')
      const anyOk = rejected.length < results.length
      const error =
        rejected.length === 0
          ? null
          : rejected.length === 1
            ? errMsg(rejected[0])
            : `${rejected.length}/${results.length} endpoints failed: ${errMsg(rejected[0])}`

      setData((d) => ({
        health: h.status === 'fulfilled' ? h.value : null,
        cells: c.status === 'fulfilled' ? c.value.cells : d.cells,
        corridors: co.status === 'fulfilled' ? co.value.corridors : d.corridors,
        vehicles: v.status === 'fulfilled' ? v.value.vehicles : d.vehicles,
        alerts: a.status === 'fulfilled' ? a.value.alerts : d.alerts,
        summary: sm.status === 'fulfilled' ? sm.value : d.summary,
        lastUpdated: anyOk ? Date.now() : d.lastUpdated,
        error,
        degraded: anyOk && rejected.length > 0,
        isOffline: false,
      }))
      return rejected.length === 0
    }

    // Chain polls after completion with exponential backoff on errors so slow/offline
    // connections never pile up overlapping requests or hammer an unreachable API.
    const loop = async () => {
      const ok = await load()
      if (ctrl.signal.aborted || ok === 'paused') return
      failures = ok ? 0 : Math.min(failures + 1, 4)
      const delay = ok ? POLL_MS : Math.min(POLL_MS * 2 ** failures, MAX_BACKOFF_MS)
      timer = setTimeout(loop, delay)
    }
    loop()
    return () => {
      ctrl.abort()
      clearTimeout(timer)
    }
  }, [tick])

  return { ...data, refresh }
}
