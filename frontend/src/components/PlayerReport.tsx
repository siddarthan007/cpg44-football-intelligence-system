import type { Analysis } from '../lib/analysis';
import { TEAM_HEX, clock } from '../lib/analysis';
import { ZONES, type Physical, type PhysicalReport } from '../lib/physical';

type Measure = { key: string; label: string; unit: string; get: (p: Physical) => number; digits?: number; fmt?: (v: number) => string };

/* How much and how hard: two short lists, each value set against the best and
   the middle of the squad in this match. */
const VOLUME: Measure[] = [
  { key: 'distance', label: 'Distance', unit: 'm', get: p => p.distance },
  { key: 'high', label: 'High-speed running', unit: 'm', get: p => p.highSpeed },
  { key: 'sprints', label: 'Sprints', unit: '', get: p => p.sprints },
  { key: 'explosive', label: 'Explosive efforts', unit: '', get: p => p.explosive },
  { key: 'acc', label: 'Accelerations', unit: '', get: p => p.accels },
  { key: 'energy', label: 'Energy', unit: 'kcal', get: p => p.energy },
];
const INTENSITY: Measure[] = [
  { key: 'top', label: 'Top speed', unit: 'km/h', get: p => p.top, digits: 1 },
  { key: 'rate', label: 'Work rate', unit: 'm/min', get: p => p.rate },
  { key: 'power', label: 'Metabolic power', unit: 'W/kg', get: p => p.power, digits: 1 },
  { key: 'ratio', label: 'Work ratio', unit: '', get: p => p.workRatio, fmt: v => `${Math.round(v * 100)}%` },
  { key: 'decel', label: 'Hardest braking', unit: 'm/s²', get: p => p.maxDecel, digits: 1 },
];

const show = (m: Measure, v: number) => m.fmt ? m.fmt(v) : v.toFixed(m.digits ?? 0);

function Bars({ title, measures, pool, a, b }: { title: string; measures: Measure[]; pool: Physical[]; a: Physical; b?: Physical }) {
  return <section className="pr-group">
    <h3>{title}</h3>
    {measures.map(m => {
      const values = pool.map(m.get).sort((x, y) => x - y);
      const best = Math.max(values[values.length - 1] ?? 0, 1e-9), mid = values[Math.floor(values.length / 2)] ?? 0;
      const va = m.get(a), vb = b ? m.get(b) : null;
      const delta = vb != null && vb > 0 ? (va - vb) / vb : null;
      return <div key={m.key} className="pr-row">
        <div className="pr-label"><span>{m.label}</span>
          <b className="num">{show(m, va)}{m.unit && <small> {m.unit}</small>}</b></div>
        <div className="pr-track" title={`Squad best ${show(m, best)}, middle ${show(m, mid)}`}>
          <i style={{ width: `${(va / best) * 100}%`, background: TEAM_HEX[a.team] }} />
          <em style={{ left: `${(mid / best) * 100}%` }} aria-hidden="true" />
        </div>
        {b && vb != null && <>
          <div className="pr-label vs"><span /><b className="num">{show(m, vb)}{delta != null && Math.abs(delta) >= 0.005 && <small className={delta > 0 ? 'up' : 'down'}> {delta > 0 ? '+' : ''}{Math.round(delta * 100)}%</small>}</b></div>
          <div className="pr-track vs"><i style={{ width: `${(vb / best) * 100}%`, borderColor: TEAM_HEX[b.team] }} /></div>
        </>}
      </div>;
    })}
  </section>;
}

/** Distance in each block of the match, with the player's own average marked. */
function Breakdown({ p, report }: { p: Physical; report: PhysicalReport }) {
  const W = 320, H = 92, pad = 14, n = report.blockCount;
  const max = Math.max(1, ...p.blocks), avg = p.blocks.reduce((x, y) => x + y, 0) / n;
  const bw = (W - 4) / n;
  return <figure className="pr-breakdown">
    <figcaption><span>Distance per {report.blockS >= 60 ? `${report.blockS / 60} min` : `${report.blockS} s`}</span><b className="num">avg {Math.round(avg)} m</b></figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Distance in each part of the match, average ${Math.round(avg)} m`}>
      {p.blocks.map((v, i) => { const h = (v / max) * (H - pad - 6);
        return <rect key={i} x={2 + i * bw + 1} y={H - pad - h} width={Math.max(1, bw - 2)} height={h} rx={1.5}
          className={v >= avg ? 'hi' : 'lo'}><title>{`${clock(i * report.blockS)}: ${Math.round(v)} m`}</title></rect>; })}
      <line x1={2} x2={W - 2} y1={H - pad - (avg / max) * (H - pad - 6)} y2={H - pad - (avg / max) * (H - pad - 6)} className="avg" />
      <text x={2} y={H - 2}>0:00</text>
      <text x={W - 2} y={H - 2} textAnchor="end">{clock(n * report.blockS)}</text>
    </svg>
  </figure>;
}

export function PlayerReport({ analysis, report, p, compare, onCompare, activity }: {
  analysis: Analysis; report: PhysicalReport; p: Physical; compare?: Physical; onCompare: (id: number | null) => void; activity?: React.ReactNode;
}) {
  const meta = new Map(analysis.players.map(x => [x.id, x]));
  const name = (t: number) => analysis.teams[String(t) as '1' | '2']?.name ?? `Team ${t}`;
  const pool = report.players.filter(x => x.minutes > 0.25 && meta.has(x.id));
  const label = (x: Physical) => meta.get(x.id)?.label ?? `#${x.id}`;
  return <div className="player-report">
    <div className="pr-head">
      <div><i className="dot" style={{ background: TEAM_HEX[p.team] }} /><strong>{label(p)}</strong>
        <span className="muted">{name(p.team)}{meta.get(p.id)?.role === 'goalkeeper' ? ', goalkeeper' : ''}, {clock(p.minutes * 60)} in view</span></div>
      <label className="pr-compare">Compare with
        <select value={compare?.id ?? ''} onChange={e => onCompare(e.target.value ? Number(e.target.value) : null)}>
          <option value="">nobody</option>
          {pool.filter(x => x.id !== p.id).sort((x, y) => label(x).localeCompare(label(y), undefined, { numeric: true }))
            .map(x => <option key={x.id} value={x.id}>{label(x)}, {name(x.team)}</option>)}
        </select>
      </label>
    </div>
    {compare && <p className="pr-legend"><span><i style={{ background: TEAM_HEX[p.team] }} />{label(p)}</span>
      <span><i className="outline" style={{ borderColor: TEAM_HEX[compare.team] }} />{label(compare)}</span>
      <span className="muted">tick: squad middle</span></p>}
    <Bars title="Volume" measures={VOLUME} pool={pool} a={p} b={compare} />
    <Bars title="Intensity" measures={INTENSITY} pool={pool} a={p} b={compare} />
    {activity}
    <Breakdown p={p} report={report} />
    <ul className="zone-split" aria-label="Distance by speed zone">{ZONES.map((z, i) => {
      const share = p.distance > 0 ? p.zones[i] / p.distance : 0;
      return <li key={z.key}><i style={{ background: z.colour }} /><span>{z.label}</span>
        <span className="zone-track"><b style={{ width: `${share * 100}%`, background: z.colour }} /></span>
        <span className="num">{Math.round(p.zones[i])} m</span><span className="num muted">{Math.round(p.zoneTime[i])} s</span></li>; })}
    </ul>
  </div>;
}
