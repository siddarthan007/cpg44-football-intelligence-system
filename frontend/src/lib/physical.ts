/* Physical output per player, worked out from the match timeline (positions
   and speeds five times a second), in the terms sports scientists use:
   distance by speed zone, work rate, high-speed and sprint efforts,
   accelerations and decelerations, and the most intense spell of the match. */
import type { Analysis } from './analysis';

export const ZONES = [
  { key: 'walk', label: 'Walk', from: 0, to: 7.2, colour: '#c9d8b6' },
  { key: 'jog', label: 'Jog', from: 7.2, to: 14.4, colour: '#9fbb83' },
  { key: 'run', label: 'Run', from: 14.4, to: 19.8, colour: '#6f9a55' },
  { key: 'high', label: 'High speed', from: 19.8, to: 25.2, colour: '#447436' },
  { key: 'sprint', label: 'Sprint', from: 25.2, to: Infinity, colour: '#1f4a22' },
] as const;

const ACCEL = 2.0;          // m/s², an acceleration or deceleration effort
const EFFORT_S = 1.0;       // a high-speed or sprint effort lasts at least this long
const GAP_S = 0.5;          // longer gaps (player out of view) are not bridged

export interface Physical {
  id: number;
  team: number;
  minutes: number;
  distance: number;              // m
  rate: number;                  // m/min
  zones: number[];               // m in each zone
  highSpeed: number;             // m above 19.8 km/h
  sprints: number;               // efforts above 25.2 km/h
  highEfforts: number;           // efforts above 19.8 km/h
  accels: number;
  decels: number;
  top: number;                   // km/h
  peak: number;                  // m/min over the most intense window
  trace: [number, number][];     // (time s, km/h), smoothed
}

export interface PhysicalReport {
  players: Physical[];
  peakWindow: number;            // s
}

const MAX_SPEED = 11;      // m/s: no footballer runs faster; more is tracking error
const MAX_ACCEL = 6;       // m/s²: about the most a player can speed up or slow down

/** Speed from positions the way tracking data is usually treated: positions
    smoothed over one second (camera and detection jitter is frame to frame,
    running is not), then a median against single spikes, then no change
    faster than a body can make. Gaps (player out of view) break the series. */
function speeds(t: number[], x: number[], y: number[]): number[] {
  const n = t.length, sx = new Array<number>(n), sy = new Array<number>(n);
  let start = 0;
  for (let i = 1; i <= n; i++) {
    if (i < n && t[i] - t[i - 1] <= GAP_S) continue;
    for (let k = start; k < i; k++) {                       // centred 5-sample (1 s) mean inside the segment
      const lo = Math.max(start, k - 2), hi = Math.min(i - 1, k + 2);
      let ax = 0, ay = 0;
      for (let j = lo; j <= hi; j++) { ax += x[j]; ay += y[j]; }
      sx[k] = ax / (hi - lo + 1); sy[k] = ay / (hi - lo + 1);
    }
    start = i;
  }
  const raw = t.map((_, i) => {
    const dt = i ? t[i] - t[i - 1] : 0;
    return dt > 0 && dt <= GAP_S ? Math.hypot(sx[i] - sx[i - 1], sy[i] - sy[i - 1]) / dt : NaN;
  });
  const med = raw.map((_, i) => {
    const w = [raw[i - 1], raw[i], raw[i + 1]].filter(Number.isFinite).sort((a, b) => a - b);
    return w.length ? w[Math.floor(w.length / 2)] : 0;
  });
  const out = med.map(v => Math.min(v, MAX_SPEED));
  for (let i = 1; i < n; i++) {
    const dt = t[i] - t[i - 1];
    if (dt > 0 && dt <= GAP_S) out[i] = Math.min(Math.max(out[i], out[i - 1] - MAX_ACCEL * dt), out[i - 1] + MAX_ACCEL * dt);
  }
  return out;
}

/** Effort counts from a boolean series: a new effort each time it turns on and holds. */
function efforts(on: boolean[], t: number[], minS: number): number {
  let n = 0, start = -1;
  for (let i = 0; i <= on.length; i++) {
    if (i < on.length && on[i]) { if (start < 0) start = i; continue; }
    if (start >= 0 && t[i - 1] - t[start] >= minS - 1e-6) n++;
    start = -1;
  }
  return n;
}

export function physicalReport(a: Analysis): PhysicalReport {
  const frames = a.timeline.frames;
  const byId = new Map<number, { team: number; t: number[]; x: number[]; y: number[] }>();
  for (const f of frames) for (const p of f.p) {
    if (p[3] === 3 || !Number.isFinite(p[1]) || !Number.isFinite(p[2])) continue;   // referee or no position
    const row = byId.get(p[0]) ?? { team: p[3], t: [], x: [], y: [] };
    row.t.push(f.t); row.x.push(p[1]); row.y.push(p[2]);
    byId.set(p[0], row);
  }
  const duration = a.match.duration_s || (frames.length ? frames[frames.length - 1].t : 0);
  // the most intense spell: a minute in a full match, shorter for short clips
  const peakWindow = duration >= 600 ? 60 : duration >= 120 ? 30 : 10;

  const players: Physical[] = [];
  for (const [id, { team, t, x, y }] of byId) {
    if (t.length < 5) continue;
    const s = speeds(t, x, y);
    const zones = [0, 0, 0, 0, 0];
    let distance = 0, seen = 0, top = 0;
    const cum: number[] = [0];
    for (let i = 1; i < s.length; i++) {
      const dt = t[i] - t[i - 1];
      const step = dt > 0 && dt <= GAP_S ? ((s[i] + s[i - 1]) / 2) * dt : 0;
      if (step > 0) {
        seen += dt; distance += step;
        const kmh = ((s[i] + s[i - 1]) / 2) * 3.6;
        zones[ZONES.findIndex(z => kmh >= z.from && kmh < z.to)] += step;
      }
      cum.push(distance);
      top = Math.max(top, s[i] * 3.6);
    }
    // accelerations over a one-second span, so single-frame noise is not an effort
    const acc = s.map((_, i) => {
      const j = Math.max(0, i - 2), k = Math.min(s.length - 1, i + 2);
      return t[k] > t[j] ? (s[k] - s[j]) / (t[k] - t[j]) : 0;
    });
    let peak = 0;
    for (let i = 0, j = 0; i < t.length; i++) {
      while (t[i] - t[j] > peakWindow) j++;
      if (t[i] - t[j] >= peakWindow * 0.9) peak = Math.max(peak, ((cum[i] - cum[j]) / (t[i] - t[j])) * 60);
    }
    const minutes = seen / 60;
    players.push({
      id, team, minutes, distance, zones,
      rate: minutes > 0 ? distance / minutes : 0,
      highSpeed: zones[3] + zones[4],
      sprints: efforts(s.map(x => x * 3.6 >= 25.2), t, EFFORT_S),
      highEfforts: efforts(s.map(x => x * 3.6 >= 19.8), t, EFFORT_S),
      accels: efforts(acc.map(x => x >= ACCEL), t, 0.4),
      decels: efforts(acc.map(x => x <= -ACCEL), t, 0.4),
      top, peak: peak || (minutes > 0 ? distance / minutes : 0),
      trace: t.map((x, i) => [x, s[i] * 3.6] as [number, number]),
    });
  }
  return { players, peakWindow };
}

export interface TeamTotals { distance: number; rate: number; highSpeed: number; sprints: number; accels: number; decels: number; top: number }

export function teamTotals(rows: Physical[]): TeamTotals {
  const sum = (f: (p: Physical) => number) => rows.reduce((acc, p) => acc + f(p), 0);
  const minutes = sum(p => p.minutes);
  return {
    distance: sum(p => p.distance), rate: minutes > 0 ? sum(p => p.distance) / minutes : 0,
    highSpeed: sum(p => p.highSpeed), sprints: sum(p => p.sprints),
    accels: sum(p => p.accels), decels: sum(p => p.decels), top: rows.reduce((m, p) => Math.max(m, p.top), 0),
  };
}
