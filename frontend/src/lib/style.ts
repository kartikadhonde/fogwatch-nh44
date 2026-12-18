import type { Classification } from './types'

export const CLASS_STYLE: Record<Classification, { color: string; label: string; dash?: string; pill: string }> = {
  CLEAR: { color: '#3ccf8e', label: 'Clear', pill: 'bg-clear/15 text-clear border-clear/40' },
  TOLL_NORMAL: { color: '#38c6d9', label: 'Toll normal', dash: '6 6', pill: 'bg-cyan/15 text-cyan border-cyan/40' },
  INCIDENT_ONE_LANE: { color: '#f5a524', label: 'One-lane incident', pill: 'bg-amber/15 text-amber border-amber/40' },
  JAM_STOP_AND_GO: { color: '#a78bfa', label: 'Stop-and-go jam', pill: 'bg-violet/15 text-violet border-violet/40' },
  SUSPECT_FOG: { color: '#ff9b8f', label: 'Suspect fog', pill: 'bg-fogred/10 text-[#ff9b8f] border-fogred/30' },
  CONFIRMED_FOG: { color: '#ff5a4e', label: 'Confirmed fog', pill: 'bg-fogred/20 text-fogred border-fogred/50' },
}

export const NO_DATA_COLOR = '#2a3a4a'
export const pct = (x: number) => `${Math.round(x * 100)}%`
export const dirLabel = (d: string) => (d.endsWith('NB') ? 'NB' : 'SB')
