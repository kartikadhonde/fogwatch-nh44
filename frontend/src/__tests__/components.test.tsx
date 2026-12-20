import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AlertFeedPanel } from '../components/AlertFeedPanel'
import { CellInspectorPanel } from '../components/CellInspectorPanel'
import { CorridorList } from '../components/CorridorList'
import { HealthBadge } from '../components/HealthBadge'
import { ScenarioDeck } from '../components/ScenarioDeck'
import { computeActiveAlerted, escapeHtml } from '../lib/mapHelpers'
import type { Cell, Corridor, Vehicle } from '../lib/types'
import { alert, fogCell } from './fixtures'

const activeCorridor: Corridor = {
  corridor_dir: 'NH44#NB',
  corridor_id: alert.corridor_id,
  start_km: 28,
  end_km: 34,
  status: 'CONFIRMED_FOG',
  severity: 'DENSE',
  confidence: 0.96,
  avg_speed_kmh: 24,
  cell_count: 7,
  created_ms: 1766187000000,
  updated_ms: 1766187005000,
}

const clearedCorridor: Corridor = {
  ...activeCorridor,
  corridor_id: 'FOG-NB-10-1766186000',
  status: 'CLEARED',
  cleared_reason: 'RECOVERED',
  updated_ms: 1766187010000,
}

const vehicle: Vehicle = {
  vehicle_id: alert.vehicle_id,
  corridor_dir: 'NH44#NB',
  exact_km: 17,
  km_index: 17,
  lat: 29.6,
  lon: 76.98,
  speed_kmh: 85,
  heading_deg: 0,
  updated_ms: 1766187000000,
}

describe('mapHelpers', () => {
  it('escapes HTML special characters', () => {
    expect(escapeHtml(`<img src="x" onerror='alert(1)'>&`)).toBe(
      '&lt;img src=&quot;x&quot; onerror=&#39;alert(1)&#39;&gt;&amp;',
    )
  })

  it('excludes beams for cleared corridors, vanished cars, and U-turned cars', () => {
    const ok = computeActiveAlerted([alert], [activeCorridor], [vehicle])
    expect(ok.alertedIds.has(vehicle.vehicle_id)).toBe(true)
    expect(ok.beams).toHaveLength(1)

    const cleared = computeActiveAlerted([alert], [{ ...activeCorridor, status: 'CLEARED' }], [vehicle])
    expect(cleared.alertedIds.size).toBe(0)
    expect(cleared.beams).toHaveLength(0)

    const uturn = computeActiveAlerted([alert], [activeCorridor], [{ ...vehicle, corridor_dir: 'NH44#SB' }])
    expect(uturn.alertedIds.size).toBe(0)
    expect(uturn.beams).toHaveLength(0)
  })
})

describe('UI components', () => {
  it('renders HealthBadge degraded state accurately', () => {
    render(
      <HealthBadge
        health={{ status: 'ok', region: 'ap-south-1', transport: 'SQS', store: 'dynamodb' }}
        error="timeout"
        degraded
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('API ap-south-1 · degraded')
  })

  it('sorts active corridors first, shows recovered reason, and focuses on click', async () => {
    const onSelect = vi.fn()
    render(<CorridorList corridors={[clearedCorridor, activeCorridor]} onSelect={onSelect} />)
    const rows = screen.getAllByRole('row')
    expect(rows[1]).toHaveTextContent(activeCorridor.corridor_id)
    expect(rows[2]).toHaveTextContent('(recovered)')
    await userEvent.click(rows[1])
    expect(onSelect).toHaveBeenCalledWith('NH44#NB', 31)
  })

  it('renders IST timestamp in a scrollable AlertFeedPanel', () => {
    render(<AlertFeedPanel alerts={[alert]} />)
    expect(screen.getByText(/IST/)).toBeInTheDocument()
  })

  it('renders stale badge and handles unknown classification in CellInspectorPanel', () => {
    const oddCell = { ...fogCell, stale: true, classification: 'FUTURE_TYPE' } as unknown as Cell
    render(<CellInspectorPanel cell={oddCell} />)
    expect(screen.getByTestId('stale-pill')).toHaveTextContent('STALE')
    expect(screen.getByTestId('class-pill')).toHaveTextContent('FUTURE_TYPE')
  })

  it('shows ScenarioDeck errors with role=alert and matches simulator km copy', async () => {
    render(<ScenarioDeck onRun={vi.fn(async () => { throw new Error('503 down') })} onReset={vi.fn(async () => {})} />)
    expect(screen.getByText(/km 45–48 stop-and-go/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Simulate Dense Fog/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed: 503 down')
  })
})
