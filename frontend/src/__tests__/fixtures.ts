import type { Alert, Cell } from '../lib/types'

export const tollCell: Cell = {
  corridor_dir: 'NH44#NB', km_index: 15, mean_speed_kmh: 19, std_speed_kmh: 2.83, unique_vehicles: 5,
  baseline_speed_kmh: 20, fog_score: 0, classification: 'TOLL_NORMAL',
  signals: { s_drop: 0, s_bidir: 0, s_crawl: 0, s_spread: 0 }, last_ping_ms: 1, updated_ms: 1,
}

export const fogCell: Cell = {
  corridor_dir: 'NH44#NB', km_index: 30, mean_speed_kmh: 24, std_speed_kmh: 2.83, unique_vehicles: 5,
  baseline_speed_kmh: 90, fog_score: 0.963, classification: 'CONFIRMED_FOG',
  signals: { s_drop: 0.8942, s_bidir: 1, s_crawl: 1, s_spread: 1 }, last_ping_ms: 1, updated_ms: 1,
}

export const alert: Alert = {
  alert_id: 'ALR-1', corridor_id: 'FOG-NB-28-1766187000', corridor_dir: 'NH44#NB', vehicle_id: 'TRK-HR38-1101',
  vehicle_km: 17, vehicle_speed_kmh: 85, fog_start_km: 28, fog_end_km: 34, distance_km: 11, eta_min: 7.76,
  severity: 'DENSE', message_en: 'FOG AHEAD: Dense fog on NH-44 northbound km 28-35',
  message_hi: 'आगे कोहरा: NH-44 उत्तर दिशा किमी 28-35 पर घना कोहरा', sns_message_id: 'local-1', sent_ms: 1766187000000,
}
