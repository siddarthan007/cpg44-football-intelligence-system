import { useEffect, useState } from 'react';
import { getJson } from './useVest';

export interface Ground { length: number; width: number; lat0: number; lon0: number; r: [[number, number], [number, number]]; t: [number, number]; error_m: number; worst_m: number; corners: { lat: number; lon: number }[] }

/** Latitude and longitude to metres on the marked pitch; the far side is the top of the board. */
export function toPitch(g: Ground, lat: number, lon: number): [number, number] {
  const e = (lon - g.lon0) * 111320 * Math.cos((g.lat0 * Math.PI) / 180), n = (lat - g.lat0) * 111320;
  const x = g.r[0][0] * e + g.r[0][1] * n + g.t[0], y = g.r[1][0] * e + g.r[1][1] * n + g.t[1];
  return [x, g.width - y];
}

export function useGround() {
  const [ground, setGround] = useState<Ground | null>(null);
  const load = () => getJson<Ground | Record<string, never>>('/api/v1/vest/ground').then(g => setGround('r' in g ? g as Ground : null)).catch(() => setGround(null));
  useEffect(() => { void load(); }, []);
  return { ground, reload: load };
}
