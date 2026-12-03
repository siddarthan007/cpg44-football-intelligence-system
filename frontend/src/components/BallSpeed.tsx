import { useMemo } from 'react';
import { Glyph } from './Glyph';
import { EFFORT } from '../vest/effort';
import type { Analysis } from '../lib/analysis';

const FULL = 120;
const tone = (v: number) => EFFORT[v < 15 ? 0 : v < 35 ? 1 : v < 60 ? 2 : v < 85 ? 3 : 4];

/** Ball speed at one moment: a number and a rail that fills. Empty while the ball is not seen. */
export function BallChip({ kmh }: { kmh: number | null | undefined }) {
  return <div className={`ballchip ${kmh == null ? 'off' : ''}`} role="status" aria-label={kmh == null ? 'Ball not seen' : `Ball ${Math.round(kmh)} km/h`}>
    <Glyph g="ball" size={16} /><b>{kmh == null ? '--' : Math.round(kmh)}</b><small>km/h</small>
    <span className="rail"><i style={{ transform: `scaleX(${kmh == null ? 0 : Math.min(1, kmh / FULL)})`, background: kmh == null ? undefined : tone(kmh) }} /></span>
  </div>;
}

/** Nearest ball speed to a time in a recording. */
export function useBallSpeed(a: Analysis | undefined, t: number): number | null {
  const rows = useMemo(() => (a?.ball_track ?? []).filter(r => r[5] != null), [a]);
  if (!rows.length) return null;
  let lo = 0, hi = rows.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (rows[m][0] < t) lo = m + 1; else hi = m; }
  const near = [rows[lo - 1], rows[lo]].filter(Boolean).sort((x, y) => Math.abs(x[0] - t) - Math.abs(y[0] - t))[0];
  return near && Math.abs(near[0] - t) < 0.16 ? near[5]! : null;
}
