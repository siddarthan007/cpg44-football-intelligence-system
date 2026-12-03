export interface Totals {
  duration_s: number; body_load: number; impacts: number[]; peak_g: number; jumps: number; best_jump_m: number | null; steps: number;
  hr_avg: number | null; hr_max: number | null; distance_m: number | null; rate_m_min?: number | null; top_kmh?: number;
  zone_m?: number[]; zone_s?: number[]; fast_m?: number; high_speed_m?: number; sprint_m?: number; sprints?: number;
  acc_bands?: number[]; dec_bands?: number[]; max_acc?: number; max_dec?: number; work_ratio?: number; energy_jkg?: number; energy_kcal?: number | null;
}
export interface HeartZones { seconds: number[] | null; trimp: number | null; hr_max: number | null; hr_max_from: 'tested' | 'age' | 'unknown'; recorded_s: number }
export interface Bin { load: number; dist: number; fast: number; top: number; hr: number | null }
/** seconds since the start, latitude, longitude, m/s, heart rate */
export type TrailPoint = [number, number, number, number, number | null];
export interface Wearer { name?: string; number?: number | null; mass_kg?: number; age?: number; hr_max?: number }
export interface VestLive {
  connected: boolean; player_id: number | null; wearer: Wearer;
  session: { id: string | null; name: string | null; started_unix: number | null; running: boolean };
  now: {
    speed_kmh: number | null; power_wkg: number | null;
    position: { lat: number; lon: number; sigma_m: number; course_deg: number } | null;
    satellites: number | null; hdop: number | null; bpm: number | null; rmssd_ms: number | null; hr_reason: string | null;
    accel_g: [number, number, number] | null; imu_fault?: boolean; imu_missing?: boolean; gps_weak?: boolean; gps_wander?: boolean; still: boolean | null; load_rate: number | null; cadence: number | null;
  };
  totals: Totals; heart_zones: HeartZones; timeline: Bin[]; accel_trace: [number, number][]; trail: TrailPoint[];
  device: { battery: { pct: number; volts?: number; charging?: boolean; minutes_left: number | null; minutes_to_full?: number | null } | null; rssi_dbm: number | null; ecg_lead_off: boolean | null; gps_rx: boolean | null };
}
export interface SessionRow {
  id: string; name: string | null; player: string | null; player_id: number | null; started_unix: number; rpe: number | null;
  totals: Totals; trimp: number | null; has_path: boolean;
}
export interface SessionFull extends Omit<SessionRow, 'trimp' | 'has_path'> { heart_zones: HeartZones; timeline: Bin[]; trail: TrailPoint[] }
export interface DayLoad { date: string; sessions: number; km: number; fast_km: number; sprint_km: number; effort: number; load: number }
export interface Injury { available: boolean; reason?: string; times_usual?: number; band?: 'usual' | 'raised' | 'high'; drivers?: string[]; scale?: { low: number; raised: number; high: number; top: number } }
export interface Soreness { available: boolean; reason?: string; have?: number; need?: number; chance?: number; usual?: number }
export interface Risk { injury: Injury; soreness: Soreness; days: DayLoad[] }
