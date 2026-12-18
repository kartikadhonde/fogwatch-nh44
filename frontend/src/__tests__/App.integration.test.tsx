import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { alert, fogCell } from './fixtures'

vi.mock('../components/CorridorMap', () => ({ CorridorMap: () => <div data-testid="map" /> }))

const state = { fog: false }
const summary = () => ({
  active_corridors: state.fog ? 2 : 0, active_fog_km: state.fog ? 14 : 0, alerts_total: state.fog ? 1 : 0,
  vehicles_tracked: 75, cells_reporting: 14, counters: {},
})
vi.mock('../lib/apiClient', () => ({
  api: {
    health: vi.fn(async () => ({ status: 'ok', region: 'ap-south-1', transport: 'LOCAL', store: 'in-memory' })),
    cells: vi.fn(async () => ({ cells: state.fog ? [fogCell] : [] })),
    corridors: vi.fn(async () => ({ corridors: [] })),
    vehicles: vi.fn(async () => ({ vehicles: [] })),
    alerts: vi.fn(async () => ({ alerts: state.fog ? [alert] : [] })),
    summary: vi.fn(async () => summary()),
    runScenario: vi.fn(async (id: string) => {
      if (id === 'DENSE_FOG_KARNAL') state.fog = true
      return { scenario_id: id, pings_sent: 75 }
    }),
    reset: vi.fn(async () => ({ reset: true })),
  },
}))

import App from '../App'
import { api } from '../lib/apiClient'

describe('App integration', () => {
  beforeEach(() => { state.fog = false })

  it('runs Dense Fog (Karnal) and shows KPIs, inspector and bilingual alert', async () => {
    render(<App />)
    await waitFor(() => expect(screen.getByTestId('kpi-fog-km')).toHaveTextContent('0'))
    expect(screen.getByText(/API ap-south-1/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /Simulate Dense Fog \(Karnal\)/ }))
    expect(api.runScenario).toHaveBeenCalledWith('DENSE_FOG_KARNAL')

    await waitFor(() => expect(screen.getByTestId('kpi-fog-km')).toHaveTextContent('14'))
    expect(screen.getByTestId('kpi-alerts')).toHaveTextContent('1')
    expect(screen.getByText(/FOG AHEAD: Dense fog/)).toBeInTheDocument()
    expect(screen.getByText(/आगे कोहरा/)).toBeInTheDocument()
    expect(screen.getByTestId('class-pill')).toHaveTextContent('CONFIRMED_FOG')
  })
})
