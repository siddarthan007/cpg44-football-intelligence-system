import { PitchLines } from './BoardPitch';
import { Glyph, type GlyphName } from './Glyph';
import { EFFORT } from '../vest/effort';
import type { Analysis, Insight } from '../lib/analysis';
import { TEAM_HEX, clock } from '../lib/analysis';

const KIND: Record<Insight['kind'], GlyphName> = { tactical: 'tactics', physical: 'run', fused: 'pulse', data: 'eye' };
const STRENGTH: Record<Insight['confidence'], [number, string]> = { high: [3, 'Strong evidence'], medium: [2, 'Fair evidence'], low: [1, 'Early sign'] };

/** The call drawn on a pitch: where the space is, or which way to go. */
function Picture({ a, c }: { a: Analysis; c: Insight }) {
  const L = a.match.pitch_length_m, W = a.match.pitch_width_m, team = c.team as 1 | 2 | 0, plan = team ? a.plan?.teams[String(team) as '1' | '2'] : undefined;
  const dir = team ? a.teams[String(team) as '1' | '2'].attack_dir : 1;
  const x = (own: number) => (dir > 0 ? own : L - own);                  // metres from the team's own goal
  let mark: React.ReactNode = null;
  if (c.id.startsWith('plan-space') && plan?.space_conceded) {
    const col = plan.space_conceded.map(r => r[0]), j = col.indexOf(Math.max(...col));
    mark = <><rect x={dir > 0 ? 0 : (L * 2) / 3} y={(j * W) / 3} width={L / 3} height={W / 3} rx={2} fill={EFFORT[4]} opacity={0.82} />
      <text x={x(L / 6)} y={(j + 0.5) * (W / 3) + 4} textAnchor="middle">{Math.round(col[j] * 100)}%</text></>;
  } else if (c.id.startsWith('plan-route') && plan?.progression) {
    const j = ['far side', 'centre', 'near side'].indexOf(plan.progression.channel), y = (j + 0.5) * (W / 3), s = dir > 0 ? 1 : -1, from = x(L * 0.25), to = x(L * 0.8);
    mark = <><rect x={0} y={(j * W) / 3} width={L} height={W / 3} fill={TEAM_HEX[team as 1 | 2]} opacity={0.35} /><path d={`M${from},${y}H${to - s * 6}`} stroke="#fff" strokeWidth={2.6} strokeLinecap="round" /><path d={`M${to - s * 9},${y - 5}L${to},${y}L${to - s * 9},${y + 5}`} fill="none" stroke="#fff" strokeWidth={2.6} strokeLinecap="round" strokeLinejoin="round" /></>;
  }
  if (!mark) return <div className="call-icon"><Glyph g={KIND[c.kind] ?? 'tactics'} size={44} /></div>;
  return <svg className="call-pitch" viewBox={`-2 -2 ${L + 4} ${W + 4}`} aria-hidden="true"><rect x={-2} y={-2} width={L + 4} height={W + 4} rx={4} fill="var(--board)" />{mark}<PitchLines L={L} W={W} kind={a.match.pitch_kind} /></svg>;
}

/** A coaching call: the picture, what to do in one line, and how sure we are. */
export function CallCard({ a, group, headline, name, onSeek }: { a: Analysis; group: Insight[]; headline: string; name: (t: number) => string; onSeek: (t: number) => void }) {
  const c = group[0], teams = group.map(x => x.team).filter((t): t is 1 | 2 => t === 1 || t === 2), [bars, word] = STRENGTH[c.confidence];
  const moments = [...new Set(group.flatMap(x => x.moments))].sort((x, y) => x - y).slice(0, 4);
  const pct = group.flatMap(x => x.evidence.filter(e => /^\d+(\.\d+)?%$/.test(e.value)).map(e => ({ ...e, team: x.team, v: parseFloat(e.value) }))), rest = c.evidence.filter(e => !/%$/.test(e.value));
  return <article className="callcard">
    <Picture a={a} c={c} />
    <div className="cc-body">
      <div className="cc-top">{(teams.length ? teams : [0]).map(t => <span key={t} className="cc-team"><i style={{ background: t ? TEAM_HEX[t] : 'var(--ink-3)' }} />{t ? name(t) : 'Both teams'}</span>)}
        <span className="cc-sure" title={word}>{[1, 2, 3].map(n => <i key={n} className={n <= bars ? 'on' : ''} />)}{word}</span></div>
      <h3>{headline}</h3>
      <p>{c.action}</p>
      {pct.length > 0 && <ul className="cc-bars">{pct.slice(0, 3).map((e, i) => <li key={i}><span>{e.label}</span><i><b style={{ width: `${e.v}%`, background: i === 0 ? (e.team ? TEAM_HEX[e.team] : 'var(--pitch)') : 'var(--rule-strong)' }} /></i><strong>{Math.round(e.v)}%</strong></li>)}</ul>}
      <div className="cc-foot">{moments.map(m => <button key={m} className="cc-moment" onClick={() => onSeek(m)}><Glyph g="play" size={11} />{clock(m)}</button>)}
        {rest.map(e => <span key={e.label}><b>{e.value}</b> {e.label.toLowerCase()}</span>)}
        <details><summary>Why</summary>{group.map(x => <p key={x.id}>{x.finding}</p>)}</details></div>
    </div>
  </article>;
}
