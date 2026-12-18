import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { CellInspectorPanel } from '../components/CellInspectorPanel'
import { fogCell, tollCell } from './fixtures'

describe('CellInspectorPanel', () => {
  it('renders Bastara toll as TOLL_NORMAL with zeroed signals', () => {
    render(<CellInspectorPanel cell={tollCell} />)
    expect(screen.getByTestId('class-pill')).toHaveTextContent('TOLL_NORMAL')
    expect(screen.getByTestId('fog-score')).toHaveTextContent('0.00')
    for (const k of ['s_drop', 's_bidir', 's_crawl', 's_spread']) expect(screen.getByTestId(`sig-${k}`)).toHaveTextContent('0%')
    expect(screen.getAllByRole('meter')).toHaveLength(4)
  })

  it('renders Karnal dense fog with four signal bars', () => {
    render(<CellInspectorPanel cell={fogCell} />)
    expect(screen.getByTestId('class-pill')).toHaveTextContent('CONFIRMED_FOG')
    expect(screen.getByTestId('fog-score')).toHaveTextContent('0.96')
    expect(screen.getByTestId('sig-s_drop')).toHaveTextContent('89%')
    expect(screen.getByTestId('sig-s_bidir')).toHaveTextContent('100%')
    for (const l of ['Speed Drop', 'Bidirectional', 'Crawl Stability', 'Spatial Spread']) expect(screen.getByText(l)).toBeInTheDocument()
  })

  it('shows a hint without a cell', () => {
    render(<CellInspectorPanel cell={null} />)
    expect(screen.getByText(/Click a cell/)).toBeInTheDocument()
  })
})
