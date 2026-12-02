import { useMemo } from 'react';
import { PitchLines } from '../components/BoardPitch';
import { heatPicture } from '../lib/heat';
import { EFFORT, speedZone } from './effort';
import { toPitch, type Ground } from './ground';
import type { TrailPoint, VestLive } from './types';

/** The player on the marked pitch: path by speed, or where the time was spent. */
export function PitchTrail({ ground: g, trail, position, view }: { ground: Ground; trail: TrailPoint[]; position?: VestLive['now']['position']; view: 'path' | 'heat' }) {
  const pts = useMemo(() => trail.map(p => toPitch(g, p[1], p[2])), [g, trail]);
  const heat = useMemo(() => {
    if (view !== 'heat') return null;
    const nx = 30, ny = Math.max(8, Math.round((nx * g.width) / g.length)), grid = Array.from({ length: ny }, () => new Array<number>(nx).fill(0));
    pts.forEach(([x, y]) => { const i = Math.floor((x / g.length) * nx), j = Math.floor((y / g.width) * ny); if (grid[j]?.[i] != null) grid[j][i] += 1; });
    const top = Math.max(...grid.flat());
    return top > 0 ? heatPicture(grid.map(r => r.map(v => v / top))) : null;
  }, [view, pts, g]);
  const me = position ? toPitch(g, position.lat, position.lon) : null, M = 6;
  return <svg className="pitch-trail" viewBox={`${-M} ${-M} ${g.length + 2 * M} ${g.width + 2 * M}`} role="img" aria-label="Player on the pitch">
    <rect x={-M} y={-M} width={g.length + 2 * M} height={g.width + 2 * M} fill="var(--board-2)" /><rect width={g.length} height={g.width} fill="var(--board)" />
    {heat && <image href={heat} width={g.length} height={g.width} preserveAspectRatio="none" />}
    <PitchLines L={g.length} W={g.width} />
    {view === 'path' && pts.slice(1).map((p, i) => trail[i + 1][0] - trail[i][0] <= 5 && <line key={i} x1={pts[i][0]} y1={pts[i][1]} x2={p[0]} y2={p[1]} stroke={EFFORT[speedZone(trail[i + 1][3] * 3.6)]} strokeWidth={0.9} strokeLinecap="round" />)}
    {me && <><circle cx={me[0]} cy={me[1]} r={Math.max(2, position!.sigma_m)} fill="#fff" opacity={0.22} /><circle cx={me[0]} cy={me[1]} r={1.7} fill="#fff" stroke="var(--ball)" strokeWidth={1} /></>}
  </svg>;
}
