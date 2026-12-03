import { PitchLines } from './BoardPitch';
import { TEAM_HEX, type Analysis, type AnalysisEvent } from '../lib/analysis';

/** The end of the pitch that was shot at: where from, the open angle, who stood there, and the ball's path. */
export function ShotView({ a, e }: { a: Analysis; e: AnalysisEvent }) {
  const L = a.match.pitch_length_m, W = a.match.pitch_width_m, gw = (a.match.goal_width_m ?? 7.32) / 2;
  const x = e.x ?? 0, y = e.y ?? 0, right = x > L / 2, gx = right ? L : 0, depth = Math.min(L / 2, Math.max(26, Math.abs(gx - x) + 8));
  const from = right ? L - depth : -2;
  const frame = a.timeline.frames.reduce((m, f) => (Math.abs(f.t - (e.t ?? 0)) < Math.abs(m.t - (e.t ?? 0)) ? f : m), a.timeline.frames[0]);
  const path = (a.ball_track ?? []).filter(r => e.t != null && r[0] >= e.t - 0.05 && r[0] <= e.t + 1.6);
  return <svg className="shotview" viewBox={`${from} ${W / 2 - 24} ${depth + 2} 48`} role="img" aria-label="Where the shot was taken">
    <rect x={from - 2} y={0} width={depth + 6} height={W} fill="var(--board)" />
    <PitchLines L={L} W={W} kind={a.match.pitch_kind} />
    <path d={`M${x},${y}L${gx},${W / 2 - gw}L${gx},${W / 2 + gw}Z`} className="cone" />
    {frame?.p.map(p => <circle key={p[0]} cx={p[1]} cy={p[2]} r={0.8} fill={TEAM_HEX[p[3]] ?? TEAM_HEX[0]} className="who" />)}
    {path.length > 1 && <path d={path.map((r, i) => `${i ? 'L' : 'M'}${r[1]},${r[2]}`).join('')} className="flight" pathLength={1} />}
    <circle cx={x} cy={y} r={1.05} className="strike" />
  </svg>;
}
