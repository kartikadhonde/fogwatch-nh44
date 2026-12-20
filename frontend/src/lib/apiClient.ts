import type { Alert, Cell, Corridor, Health, ScenarioId, Snapshot, Summary, Vehicle } from './types'

export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number, public details: unknown = {}) {
    super(message)
    this.name = 'ApiError'
  }
}

export function normalizeBase(url: string | undefined): string {
  return (url && url.trim() ? url.trim() : 'http://127.0.0.1:3000').replace(/\/+$/, '')
}

const BASE = normalizeBase(import.meta.env.VITE_API_BASE_URL)

interface Opts {
  method?: 'GET' | 'POST'; body?: unknown; signal?: AbortSignal; query?: Record<string, string>; timeoutMs?: number
}

export const REQUEST_TIMEOUT_MS = 8000
export const MUTATION_TIMEOUT_MS = 20000

function makeRequestId(): string | undefined {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return undefined
}

export async function request<T>(path: string, opts: Opts = {}, base: string = BASE): Promise<T> {
  if (opts.signal?.aborted) {
    throw new DOMException('aborted', 'AbortError')
  }
  const method = opts.method ?? 'GET'
  const qs = opts.query ? '?' + new URLSearchParams(opts.query).toString() : ''
  // One controller aborts on either the caller's signal or our timeout, so a stalled
  // connection can never hang a request forever.
  const ctrl = new AbortController()
  let timedOut = false
  const onAbort = () => ctrl.abort()
  opts.signal?.addEventListener('abort', onAbort)
  const timeoutMs = opts.timeoutMs ?? (method === 'POST' ? MUTATION_TIMEOUT_MS : REQUEST_TIMEOUT_MS)
  const timer = setTimeout(() => { timedOut = true; ctrl.abort() }, timeoutMs)
  const headers: Record<string, string> = {}
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  const rid = makeRequestId()
  if (rid) headers['X-Request-Id'] = rid
  let res: Response
  let json: { ok?: boolean; data?: T; error?: { code: string; message: string; details?: unknown } }
  try {
    res = await fetch(`${normalizeBase(base)}${path}${qs}`, {
      method,
      headers: Object.keys(headers).length ? headers : undefined,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: ctrl.signal,
    })
    try {
      json = await res.json()
    } catch (e) {
      if (ctrl.signal.aborted) throw e
      if (res.status === 429) {
        throw new ApiError('RATE_LIMITED', 'Too many requests — retrying', 429)
      }
      if (res.status === 502 || res.status === 503 || res.status === 504) {
        throw new ApiError('UNAVAILABLE', `Service temporarily unavailable (HTTP ${res.status}) — retrying`, res.status)
      }
      throw new ApiError('BAD_RESPONSE', `Non-JSON response (${res.status})`, res.status)
    }
  } catch (e) {
    if (timedOut) throw new ApiError('TIMEOUT', 'API did not respond in time', 0)
    throw e
  } finally {
    clearTimeout(timer)
    opts.signal?.removeEventListener('abort', onAbort)
  }
  if (!json || typeof json !== 'object' || Array.isArray(json)) {
    throw new ApiError('BAD_RESPONSE', `Invalid JSON envelope (${res.status})`, res.status)
  }
  if (!json.ok) {
    const e = json.error ?? { code: 'UNKNOWN', message: `HTTP ${res.status}` }
    throw new ApiError(e.code, e.message, res.status, e.details)
  }
  return json.data as T
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>('/api/v1/health', { signal }),
  corridors: (signal?: AbortSignal) => request<{ corridors: Corridor[] }>('/api/v1/corridors', { signal }),
  cells: (signal?: AbortSignal) => request<{ cells: Cell[] }>('/api/v1/cells', { signal }),
  vehicles: (signal?: AbortSignal) => request<{ vehicles: Vehicle[] }>('/api/v1/vehicles', { signal }),
  alerts: (signal?: AbortSignal) =>
    request<{ alerts: Alert[] }>('/api/v1/alerts', { signal, query: { limit: '50' } }),
  summary: (signal?: AbortSignal) => request<Summary>('/api/v1/metrics/summary', { signal }),
  snapshot: (signal?: AbortSignal) =>
    request<Snapshot>('/api/v1/snapshot', { signal, query: { limit: '50' } }),
  runScenario: (scenario_id: ScenarioId, signal?: AbortSignal) =>
    request<{ scenario_id: string; pings_sent: number }>('/api/v1/scenarios/run', {
      method: 'POST', body: { scenario_id }, signal,
    }),
  reset: (signal?: AbortSignal) => request<{ reset: boolean }>('/api/v1/scenarios/reset', { method: 'POST', signal }),
}
