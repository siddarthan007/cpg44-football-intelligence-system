/* Physical output per player, worked out from the match timeline (positions
   and speeds five times a second), in the terms sports scientists use:
   distance by speed zone, work rate, high-speed and sprint efforts,
   accelerations and decelerations, and the most intense spell of the match. */
import type { Analysis } from './analysis';

export const ZONES = [
  { key: 'walk', label: 'Walk', from: 0, to: 7.2, colour: '#d3ecc4' },
  { key: 'jog', label: 'Jog', from: 7.2, to: 14.4, colour: '#f5dc6b' },
  { key: 'run', label: 'Run', from: 14.4, to: 19.8, colour: '#f5a742' },
  { key: 'high', label: 'High speed', from: 19.8, to: 25.2, colour: '#e2582d' },
  { key: 'sprint', label: 'Sprint', from: 25.2, to: Infinity, colour: '#a51e3c' },
] as const;

const ACCEL = 2.0;          // m/s², an acceleration or deceleration effort
const EFFORT_S = 1.0;       // a high-speed or sprint effort lasts at least this long
const GAP_S = 0.5;          // longer gaps (player out of view) are not bridged

const G = 9.81;
const KT = 1.29;                 // terrain constant for grass (di Prampero)
const HIGH_POWER = 20;           // W/kg: high metabolic power (Osgnach et al. 2010)
const ACTIVE = 2.0;              // m/s: above walking pace counts as working

/** Energy cost of running (J/kg/m) at forward acceleration a: the equivalent-slope
    model (di Prampero 2005) with Minetti's gradient-cost polynomial, on grass. */
function energyCost(a: number): number {
  const es = Math.max(-0.45, Math.min(0.45, a / G));
  const c = 155.4 * es ** 5 - 30.4 * es ** 4 - 43.3 * es ** 3 + 46.3 * es ** 2 + 19.5 * es + 3.6;
  return c * Math.sqrt(es * es + 1) * KT;
}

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
  zoneTime: number[];            // s in each zone
  power: number;                 // W/kg, average metabolic power
  energyJkg: number;             // J/kg: metabolic energy, independent of body mass
  energy: number;                // kcal at the player's body mass
  explosive: number;             // efforts at 20 W/kg or more, held a second
  maxAccel: number;              // m/s²
  maxDecel: number;              // m/s², as a positive number
  workRatio: number;             // share of time above walking pace
  blocks: number[];              // m in each breakdown block
}

export interface PhysicalReport {
  players: Physical[];
  peakWindow: number;            // s
  blockS: number;                // length of a breakdown block, s
  blockCount: number;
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
  // faster than a footballer can run is a tracking error, not a top speed: take the last sound value
  const out: number[] = [];
  med.forEach((v, i) => out.push(v <= MAX_SPEED ? v : i && t[i] - t[i - 1] <= GAP_S ? out[i - 1] : 0));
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

/** Body mass used to turn energy per kg into kcal: a vest wearer's own weight
    where the coach entered it, otherwise the squad figure the coach can change. */
export const SQUAD_MASS_KG = 75;      // a typical adult outfield player
export type MassOf = (id: number) => number;

export function physicalReport(a: Analysis, massOf: MassOf = () => SQUAD_MASS_KG): PhysicalReport {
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
  // breakdown blocks: five minutes over a match, about twelve blocks for a clip
  const blockS = duration >= 1800 ? 300 : duration >= 300 ? 60 : Math.max(2, Math.round(duration / 12));
  const blockCount = Math.max(1, Math.ceil(duration / blockS));

  const players: Physical[] = [];
  for (const [id, { team, t, x, y }] of byId) {
    if (t.length < 5) continue;
    const s = speeds(t, x, y);
    const zones = [0, 0, 0, 0, 0], zoneTime = [0, 0, 0, 0, 0];
    const blocks = new Array<number>(blockCount).fill(0);
    let distance = 0, seen = 0, top = 0, active = 0;
    const cum: number[] = [0];
    for (let i = 1; i < s.length; i++) {
      const dt = t[i] - t[i - 1];
      const step = dt > 0 && dt <= GAP_S ? ((s[i] + s[i - 1]) / 2) * dt : 0;
      if (step > 0) {
        seen += dt; distance += step;
        const kmh = ((s[i] + s[i - 1]) / 2) * 3.6;
        const zi = ZONES.findIndex(z => kmh >= z.from && kmh < z.to);
        zones[zi] += step; zoneTime[zi] += dt;
        if ((s[i] + s[i - 1]) / 2 >= ACTIVE) active += dt;
        blocks[Math.min(blockCount - 1, Math.floor(t[i] / blockS))] += step;
      }
      cum.push(distance);
      if (i >= 2 && t[i] - t[i - 2] <= 2 * GAP_S) top = Math.max(top, Math.min(s[i], s[i - 1], s[i - 2]) * 3.6);   // held, not touched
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
    // metabolic power and energy from speed and its one-second change
    let energyJ = 0, powerT = 0;
    const hot: boolean[] = [];
    for (let i = 0; i < s.length; i++) {
      const dt = i ? t[i] - t[i - 1] : 0;
      const pw = Math.min(120, Math.max(0, energyCost(acc[i]) * s[i]));
      hot.push(pw >= HIGH_POWER);
      if (dt > 0 && dt <= GAP_S) { energyJ += pw * dt; powerT += dt; }
    }
    const minutes = seen / 60;
    players.push({
      zoneTime, blocks,
      power: powerT > 0 ? energyJ / powerT : 0,
      energyJkg: energyJ, energy: (energyJ * massOf(id)) / 4184,
      explosive: efforts(hot, t, EFFORT_S),
      maxAccel: Math.max(0, ...acc),
      maxDecel: Math.max(0, ...acc.map(x => -x)),
      workRatio: seen > 0 ? active / seen : 0,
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
  return { players, peakWindow, blockS, blockCount };
}

export interface TeamTotals { distance: number; rate: number; highSpeed: number; sprints: number; accels: number; decels: number; top: number; explosive: number; energy: number }

export function teamTotals(rows: Physical[]): TeamTotals {
  const sum = (f: (p: Physical) => number) => rows.reduce((acc, p) => acc + f(p), 0);
  const minutes = sum(p => p.minutes);
  return {
    distance: sum(p => p.distance), rate: minutes > 0 ? sum(p => p.distance) / minutes : 0,
    highSpeed: sum(p => p.highSpeed), sprints: sum(p => p.sprints),
    accels: sum(p => p.accels), decels: sum(p => p.decels), top: rows.reduce((m, p) => Math.max(m, p.top), 0),
    explosive: sum(p => p.explosive), energy: sum(p => p.energy),
  };
}
