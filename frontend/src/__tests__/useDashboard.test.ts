import { renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fogCell } from './fixtures'

vi.mock('../lib/apiClient', () => ({
  api: {
    health: vi.fn(),
    cells: vi.fn(),
    corridors: vi.fn(),
    vehicles: vi.fn(),
    alerts: vi.fn(),
    summary: vi.fn(),
  },
}))

import { api } from '../lib/apiClient'
import { useDashboard } from '../lib/useDashboard'

describe('useDashboard resilience', () => {
  afterEach(() => vi.restoreAllMocks())

  it('keeps fulfilled slices when one endpoint fails (partial outage)', async () => {
    vi.mocked(api.health).mockResolvedValue({ status: 'ok', region: 'ap-south-1', transport: 'SQS', store: 'dynamodb' })
    vi.mocked(api.cells).mockResolvedValue({ cells: [fogCell] })
    vi.mocked(api.corridors).mockResolvedValue({ corridors: [] })
    vi.mocked(api.vehicles).mockResolvedValue({ vehicles: [] })
    vi.mocked(api.alerts).mockRejectedValue(new Error('timeout'))
    vi.mocked(api.summary).mockResolvedValue({
      active_corridors: 1, active_fog_km: 7, alerts_total: 0, vehicles_tracked: 5, cells_reporting: 1, counters: {},
    })

    const { result } = renderHook(() => useDashboard())
    await waitFor(() => expect(result.current.cells).toHaveLength(1))
    expect(result.current.degraded).toBe(true)
    expect(result.current.error).toBe('timeout')
    expect(result.current.health?.region).toBe('ap-south-1')
    expect(result.current.lastUpdated).not.toBeNull()
  })
})
