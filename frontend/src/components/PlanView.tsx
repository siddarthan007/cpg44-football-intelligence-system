import type { Analysis } from '../lib/analysis';
import { TEAM_HEX } from '../lib/analysis';
import { EFFORT } from '../vest/effort';
import { PitchLines } from './BoardPitch';

type TeamPlan = NonNullable<Analysis['plan']>['teams']['1'];

function Shape({ a, team, plan, phase }: { a: Analysis; team: 1 | 2; plan: TeamPlan; phase: 'with_ball' | 'without_ball' }) {
  const L = a.match.pitch_length_m, W = a.match.pitch_width_m;
  const f = plan.formation[phase], k = L / 105;          // marks drawn for a full pitch, smaller on a futsal court
  const empty = !f.shape && f.positions.length === 0;
  return <figure className="plan-fig">
    <svg viewBox={`-2 -2 ${L + 4} ${W + 4}`} role="img" aria-label={`${plan.name} ${phase.replace('_', ' ')}: ${f.shape ?? 'shape unclear'}`}>
      <rect x={-2} y={-2} width={L + 4} height={W + 4} rx={4} fill="var(--board)" />
      <PitchLines L={L} W={W} kind={a.match.pitch_kind} />
      {empty && <g transform={`translate(${L / 2},${W / 2}) scale(${k})`}>
        <rect x={-21} y={-4.2} width={42} height={8.4} rx={2} fill="var(--sheet)" stroke="var(--rule-strong)" strokeWidth={0.2} />
        <text y={1.3} textAnchor="middle" style={{ font: '500 3.6px var(--text)', fill: 'var(--ink-2)' }}>
          {phase === 'with_ball' ? 'Not seen on the ball' : 'Not seen defending'}</text></g>}
      {f.positions.map(([id, x, y]) => <g key={id} transform={`translate(${x},${y}) scale(${k})`}>
        <circle r={2.6} fill={TEAM_HEX[team]} stroke="#fff" strokeWidth={0.35} /><text y={0.9} textAnchor="middle" style={{ font: '700 2.4px var(--mono)', fill: '#fff' }}>{id}</text></g>)}
    </svg>
    <figcaption>
      <span className="muted">{phase === 'with_ball' ? 'with the ball' : 'without the ball'}</span>
      <b className="num">{f.shape ?? (empty ? '' : f.players_seen < 8 ? `${f.players_seen} seen` : 'unclear')}</b></figcaption>
  </figure>;
}

function Space({ a, zones, team }: { a: Analysis; zones: number[][]; team: 1 | 2 }) {
  // zones[channel][third], third 0 = own defensive third
  const L = a.match.pitch_length_m, W = a.match.pitch_width_m, flip = a.teams[String(team) as '1' | '2'].attack_dir < 0;
  return <figure className="plan-fig"><svg viewBox={`-2 -2 ${L + 4} ${W + 4}`} role="img" aria-label="Space the other side controls when this side defends">
    <rect x={-2} y={-2} width={L + 4} height={W + 4} rx={4} fill="var(--board)" />
    {zones.map((row, j) => row.map((v, i) => { const x = ((flip ? 2 - i : i) * L) / 3;
      return <g key={`${j}-${i}`}><rect x={x + 0.6} y={(j * W) / 3 + 0.6} width={L / 3 - 1.2} height={W / 3 - 1.2} rx={2} fill={EFFORT[Math.min(4, Math.floor(v * 5))]} opacity={0.3 + v * 0.6} />
        <text x={x + L / 6} y={(j + 0.5) * (W / 3) + 2.6} textAnchor="middle" className="plan-pct" style={{ fontSize: 8 * L / 105, fill: v >= 0.6 ? '#fff' : undefined }}>{Math.round(v * 100)}</text></g>; }))}
    <PitchLines L={L} W={W} kind={a.match.pitch_kind} /></svg>
    <figcaption><span>space given up when defending, %</span></figcaption></figure>;
}

function Route({ a, team, p }: { a: Analysis; team: 1 | 2; p: TeamPlan }) {
  if (!p.progression) return null;
  const L = a.match.pitch_length_m, W = a.match.pitch_width_m, j = ['far side', 'centre', 'near side'].indexOf(p.progression.channel), y = (j + 0.5) * (W / 3), d = a.teams[String(team) as '1' | '2'].attack_dir, k = L / 105, x1 = d > 0 ? 14 * k : L - 14 * k, x2 = d > 0 ? L - 16 * k : 16 * k;
  return <figure className="plan-fig"><svg viewBox={`-2 -2 ${L + 4} ${W + 4}`} role="img" aria-label={`Passes most often on towards the ${p.progression.channel}`}>
    <rect x={-2} y={-2} width={L + 4} height={W + 4} rx={4} fill="var(--board)" /><rect y={(j * W) / 3} width={L} height={W / 3} fill={TEAM_HEX[team]} opacity={0.45} /><PitchLines L={L} W={W} kind={a.match.pitch_kind} />
    <path d={`M${x1},${y}H${x2}M${x2 - d * 7 * k},${y - 6 * k}L${x2},${y}L${x2 - d * 7 * k},${y + 6 * k}`} fill="none" stroke="#fff" strokeWidth={2.4 * k} strokeLinecap="round" strokeLinejoin="round" /></svg>
    <figcaption><span>best pass most often: {p.progression.channel}</span><b>{Math.round(p.progression.share * 100)}%</b></figcaption></figure>;
}

export function PlanView({ a }: { a: Analysis }) {
  if (!a.plan) return <div className="empty">Analyse this match again to build the plan</div>;
  return <div className="plan">{([1, 2] as const).map(team => { const p = a.plan!.teams[String(team) as '1' | '2'];
    return <section key={team} aria-label={p.name}><h2><i style={{ background: TEAM_HEX[team] }} />{p.name}</h2>
      <div className="plan-grid"><Shape a={a} team={team} plan={p} phase="with_ball" /><Shape a={a} team={team} plan={p} phase="without_ball" />
        {p.space_conceded && <Space a={a} zones={p.space_conceded} team={team} />}<Route a={a} team={team} p={p} /></div></section>; })}</div>;
}
