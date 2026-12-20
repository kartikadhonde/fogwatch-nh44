export type Direction = 'NB' | 'SB'
export type Classification =
  | 'CLEAR' | 'TOLL_NORMAL' | 'INCIDENT_ONE_LANE' | 'JAM_STOP_AND_GO' | 'SUSPECT_FOG' | 'CONFIRMED_FOG'

export interface Signals { s_drop: number; s_bidir: number; s_crawl: number; s_spread: number }

export interface Cell {
  corridor_dir: string; km_index: number; mean_speed_kmh: number; std_speed_kmh: number
  unique_vehicles: number; baseline_speed_kmh: number; fog_score: number
  classification: Classification; signals: Signals; last_ping_ms: number; updated_ms: number
  stale?: boolean
}

export interface Corridor {
  corridor_dir: string; corridor_id: string; start_km: number; end_km: number
  status: 'CONFIRMED_FOG' | 'CLEARED'; severity: 'DENSE' | 'MODERATE'; confidence: number
  avg_speed_kmh: number; cell_count: number; reporting_cell_count?: number
  created_ms: number; updated_ms: number
  cleared_reason?: 'RECOVERED' | 'SIGNAL_LOST' | 'MERGED'
}

export interface Vehicle {
  vehicle_id: string; corridor_dir: string; exact_km: number; km_index: number
  lat: number; lon: number; speed_kmh: number; heading_deg: number; updated_ms: number
}

export interface Alert {
  alert_id: string; corridor_id: string; corridor_dir: string; vehicle_id: string
  vehicle_km: number; vehicle_speed_kmh: number; fog_start_km: number; fog_end_km: number
  distance_km: number; eta_min: number; severity: string; message_en: string; message_hi: string
  sns_message_id: string; sent_ms: number
}

export interface Summary {
  active_corridors: number; active_fog_km: number; alerts_total: number
  vehicles_tracked: number; cells_reporting: number; counters: Record<string, number>
}

export interface Health { status: string; region: string; transport: string; store: string }

export interface Snapshot {
  health: Health; cells: Cell[]; corridors: Corridor[]; vehicles: Vehicle[]
  alerts: Alert[]; summary: Summary
}

export type ScenarioId =
  | 'NORMAL_FLOW' | 'BASTARA_TOLL_NORMAL' | 'SINGLE_LANE_CRASH' | 'DEAD_STOP_JAM'
  | 'DENSE_FOG_KARNAL' | 'FOG_EXPANSION' | 'FOG_CLEARANCE'
