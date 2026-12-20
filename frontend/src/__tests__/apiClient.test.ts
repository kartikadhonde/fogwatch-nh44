import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, normalizeBase, request } from '../lib/apiClient'

const ok = (data: unknown) => new Response(JSON.stringify({ ok: true, data, meta: {} }), { status: 200 })

describe('apiClient', () => {
  afterEach(() => vi.restoreAllMocks())

  it('normalizes trailing slashes', async () => {
    expect(normalizeBase('https://x.example.com///')).toBe('https://x.example.com')
    expect(normalizeBase(undefined)).toBe('http://127.0.0.1:3000')
    const f = vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({}))
    await request('/api/v1/health', {}, 'https://x.example.com/')
    expect(f.mock.calls[0][0]).toBe('https://x.example.com/api/v1/health')
  })

  it('unwraps {ok:true, data}', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(ok({ status: 'ok' }))
    await expect(request('/api/v1/health')).resolves.toEqual({ status: 'ok' })
  })

  it('rejects {ok:false} into ApiError', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ ok: false, error: { code: 'UNKNOWN_SCENARIO', message: 'bad', details: {} } }), { status: 400 }),
    )
    const err: ApiError = await request('/api/v1/scenarios/run', { method: 'POST', body: {} }).catch((e: ApiError) => e) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.code).toBe('UNKNOWN_SCENARIO')
    expect(err.status).toBe(400)
  })

  it('aborts cleanly via AbortController', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((_u, init) =>
      new Promise((_r, reject) => init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))),
    )
    const ctrl = new AbortController()
    const p = request('/api/v1/cells', { signal: ctrl.signal })
    ctrl.abort()
    await expect(p).rejects.toMatchObject({ name: 'AbortError' })
  })

  it('times out a stalled request with a TIMEOUT ApiError', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((_u, init) =>
      new Promise((_r, reject) => init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))),
    )
    const err = await request('/api/v1/cells', { timeoutMs: 20 }).catch((e: ApiError) => e) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.code).toBe('TIMEOUT')
  })

  it('maps 502 non-JSON gateway responses to UNAVAILABLE', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<html>Bad Gateway</html>', { status: 502 }))
    const err = await request('/api/v1/health').catch((e: ApiError) => e) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.code).toBe('UNAVAILABLE')
    expect(err.message).toContain('HTTP 502')
  })

  it('maps 429 non-JSON responses to RATE_LIMITED and rejects null JSON bodies', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('Too Many Requests', { status: 429 }))
    const err429 = await request('/api/v1/health').catch((e: ApiError) => e) as ApiError
    expect(err429).toBeInstanceOf(ApiError)
    expect(err429.code).toBe('RATE_LIMITED')

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('null', { status: 200 }))
    const errNull = await request('/api/v1/health').catch((e: ApiError) => e) as ApiError
    expect(errNull).toBeInstanceOf(ApiError)
    expect(errNull.code).toBe('BAD_RESPONSE')
  })

  it('short-circuits an already-aborted signal without calling fetch', async () => {
    const f = vi.spyOn(globalThis, 'fetch')
    const ctrl = new AbortController()
    ctrl.abort()
    await expect(request('/api/v1/cells', { signal: ctrl.signal })).rejects.toMatchObject({ name: 'AbortError' })
    expect(f).not.toHaveBeenCalled()
  })
})
