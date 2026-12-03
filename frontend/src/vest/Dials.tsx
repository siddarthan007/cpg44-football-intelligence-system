import { useId, useRef, useState } from 'react';
import { EFFORT, loadZone, mmss } from './effort';
import type { Bin } from './types';

const polar = (cx: number, cy: number, r: number, deg: number) => [cx + r * Math.cos((deg * Math.PI) / 180), cy + r * Math.sin((deg * Math.PI) / 180)];
const arc = (cx: number, cy: number, r: number, a: number, b: number) => {
  const [x1, y1] = polar(cx, cy, r, a), [x2, y2] = polar(cx, cy, r, b);
  return `M${x1.toFixed(2)},${y1.toFixed(2)}A${r},${r} 0 ${b - a > 180 ? 1 : 0} 1 ${x2.toFixed(2)},${y2.toFixed(2)}`;
};
const FROM = 150, SWEEP = 240;

/** A dial with its zones drawn pale and filled up to the reading. */
export function Dial({ value, min = 0, max, zones, mark, label, unit, sub, digits = 0, size = 'm' }: {
  value: number | null | undefined; min?: number; max: number; zones?: { from: number; colour: string }[]; mark?: number | null;
  label: string; unit: string; sub?: React.ReactNode; digits?: number; size?: 'm' | 'l';
}) {
  const W = 200, c = W / 2, R = 82, T = 15;
  const at = (v: number) => FROM + SWEEP * Math.min(1, Math.max(0, (v - min) / (max - min)));
  const segs = (zones?.length ? zones : [{ from: min, colour: 'var(--ink)' }]).map((z, i, all) => ({ ...z, to: all[i + 1]?.from ?? max })).filter(z => z.to > min);
  const v = value ?? null;
  return <figure className={`dial ${size}`}>
    <svg viewBox="0 0 200 152" role="img" aria-label={`${label}: ${v == null ? 'no reading' : `${v.toFixed(digits)} ${unit}`}`}>
      {segs.map((z, i) => {
        const a = at(Math.max(z.from, min)) + (i ? 1.2 : 0), b = at(z.to) - (i < segs.length - 1 ? 1.2 : 0);
        const fill = v == null ? a : Math.min(b, at(v));
        return <g key={i}>
          <path d={arc(c, c, R, a, b)} stroke={z.colour} strokeWidth={T} className="dial-track" />
          {v != null && fill > a && <path d={arc(c, c, R, a, fill)} stroke={z.colour} strokeWidth={T} className="dial-fill" />}
        </g>;
      })}
      {v != null && (() => { const [x1, y1] = polar(c, c, R - 13, at(v)), [x2, y2] = polar(c, c, R + 13, at(v));
        return <line x1={x1} y1={y1} x2={x2} y2={y2} className="dial-hand" />; })()}
      {mark != null && mark > min && (() => { const [x, y] = polar(c, c, R - 17, at(mark)); return <circle cx={x} cy={y} r={3} className="dial-mark" />; })()}
      <text x={c} y={c + 8} className={`dial-value ${v == null ? 'none' : ''}`}>{v == null ? '--' : v.toFixed(digits)}</text>
      <text x={c} y={c + 28} className="dial-unit">{unit}</text>
    </svg>
    <figcaption><b>{label}</b>{sub && <span>{sub}</span>}</figcaption>
  </figure>;
}

/** Acceleration as a dot on a target: rings at half a g and one g, with its recent path. */
export function GBall({ g, trace }: { g: [number, number, number] | undefined; trace: [number, number][] }) {
  const past = useRef<[number, number][]>([]);
  const [x, y, z] = g ?? [0, 0, 0];
  const s = 62, c = 80, clamp = (v: number) => Math.max(-1.1, Math.min(1.1, v));
  past.current = [...past.current.slice(-14), [clamp(x), clamp(y)]];
  const mag = Math.hypot(x, y, z), peak = trace.reduce((m, p) => Math.max(m, p[1]), 0);
  const zone = mag < 0.3 ? 0 : mag < 0.7 ? 1 : mag < 1.2 ? 2 : mag < 2 ? 3 : 4;
  const W = 150, H = 44, top = Math.max(1.5, peak);
  const t1 = trace.length ? trace[trace.length - 1][0] : 0;
  const line = trace.map(([t, v], i) => `${i ? 'L' : 'M'}${(W - ((t1 - t) / 12) * W).toFixed(1)},${(H - (v / top) * (H - 4)).toFixed(1)}`).join('');
  return <figure className="gball">
    <svg viewBox="0 0 160 160" role="img" aria-label={`Acceleration ${mag.toFixed(1)} g`}>
      <circle cx={c} cy={c} r={s * 1.1} className="ring edge" /><circle cx={c} cy={c} r={s} className="ring" /><circle cx={c} cy={c} r={s / 2} className="ring" />
      <path d={`M${c - s * 1.1},${c}H${c + s * 1.1}M${c},${c - s * 1.1}V${c + s * 1.1}`} className="ring" />
      <text x={c + 3} y={c - s / 2 - 3}>0.5 g</text><text x={c + 3} y={c - s - 3}>1 g</text>
      {past.current.map(([px, py], i) => <circle key={i} cx={c + px * s} cy={c - py * s} r={2 + i * 0.25} fill={EFFORT[zone]} opacity={0.12 + i * 0.05} />)}
      <circle cx={c + clamp(x) * s} cy={c - clamp(y) * s} r={9} fill={EFFORT[zone]} className="ball" />
    </svg>
    <div className="gball-side">
      <b className="big">{g ? mag.toFixed(1) : '--'}<i>g</i></b>
      <svg viewBox={`0 0 ${W} ${H}`} className="spark" aria-hidden="true"><path d={line} /></svg>
      <span>hardest in 12 s: {peak.toFixed(1)} g</span>
    </div>
    <figcaption><b>Acceleration</b></figcaption>
  </figure>;
}

/** A ring that fills as today's figure reaches the player's usual. */
export function FillRing({ value, usual, label, unit, digits = 0 }: { value: number; usual: number | null; label: string; unit: string; digits?: number }) {
  const R = 64, C = 2 * Math.PI * R, share = usual ? value / usual : 0, over = share > 1.25;
  return <figure className="fillring">
    <svg viewBox="0 0 160 160" role="img" aria-label={`${label} ${value.toFixed(digits)} ${unit}${usual ? `, ${Math.round(share * 100)}% of usual` : ''}`}>
      <circle cx={80} cy={80} r={R} className="bg" />
      {usual != null && <circle cx={80} cy={80} r={R} className="fg" stroke={over ? EFFORT[4] : share > 1 ? EFFORT[3] : share > 0.75 ? EFFORT[2] : share > 0.4 ? EFFORT[1] : EFFORT[0]}
        strokeDasharray={`${Math.min(1, share) * C} ${C}`} transform="rotate(-90 80 80)" />}
      <text x={80} y={84} className="dial-value">{value.toFixed(digits)}</text>
      <text x={80} y={104} className="dial-unit">{unit}</text>
    </svg>
    <figcaption><b>{label}</b><span>{usual != null ? `${Math.round(share * 100)}% of usual` : 'no usual yet'}</span></figcaption>
  </figure>;
}

/** One stacked bar of the five effort zones, with the share of each written inside when it fits. */
export function ZoneStrip({ values, names, fmt, empty }: { values: number[] | null | undefined; names: readonly string[]; fmt: (v: number) => string; empty: string }) {
  const total = values?.reduce((a, b) => a + b, 0) ?? 0;
  return <div className="zonestrip">
    <div className="zs-bar" role="img" aria-label={total > 0 ? names.map((n, i) => `${n} ${fmt(values![i])}`).join(', ') : empty}>
      {total > 0 ? values!.map((v, i) => v > 0 && <i key={i} style={{ flexGrow: v, background: EFFORT[i] }} title={`${names[i]}: ${fmt(v)}`} />) : <span>{empty}</span>}
    </div>
    <ul>{names.map((n, i) => <li key={n}><i style={{ background: EFFORT[i] }} />{n}<b>{total > 0 ? fmt(values![i]) : ''}</b></li>)}</ul>
  </div>;
}

/** Speeding up on the right, braking on the left, three strengths each. */
export function EffortBars({ acc, dec }: { acc?: number[]; dec?: number[] }) {
  const max = Math.max(4, ...(acc ?? []), ...(dec ?? []));
  return <div className="efforts" role="table" aria-label="Accelerations and braking by strength">
    <div className="ef-head"><span>Braking</span><span /><span>Speeding up</span></div>
    {['2 to 3', '3 to 4', '4 +'].map((n, i) => <div className="ef-row" role="row" key={n}>
      <span className="ef-bar left"><b>{dec ? dec[i] : ''}</b><i style={{ width: `${((dec?.[i] ?? 0) / max) * 100}%`, background: EFFORT[i + 2] }} /></span>
      <span className="ef-name">{n}</span>
      <span className="ef-bar"><i style={{ width: `${((acc?.[i] ?? 0) / max) * 100}%`, background: EFFORT[i + 2] }} /><b>{acc ? acc[i] : ''}</b></span>
    </div>)}
    <div className="ef-foot">m/s²</div>
  </div>;
}

/** The session as a skyline: one bar for each half minute, its colour how hard it was, with heart rate below. */
export function Skyline({ bins, hrMax }: { bins: Bin[]; hrMax: number | null }) {
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const W = 1000, H = 130, HR = 64, n = Math.max(24, bins.length);
  // long sessions: join bars so each stays wide enough to see
  const step = Math.max(1, Math.ceil(n / 120)), bars: (Bin & { from: number })[] = [];
  for (let i = 0; i < bins.length; i += step) {
    const g = bins.slice(i, i + step), hr = g.filter(b => b.hr != null);
    bars.push({ from: i, load: g.reduce((a, b) => a + b.load, 0) / g.length, dist: g.reduce((a, b) => a + b.dist, 0), fast: g.reduce((a, b) => a + b.fast, 0),
      top: Math.max(...g.map(b => b.top)), hr: hr.length ? hr.reduce((a, b) => a + b.hr!, 0) / hr.length : null });
  }
  const slots = Math.max(24, bars.length), bw = W / slots;
  const max = Math.max(6, ...bars.map(b => b.load * 2));                     // load a minute
  const hrs = bars.map(b => b.hr).filter((v): v is number => v != null);
  const lo = Math.min(60, ...hrs) - 5, hi = Math.max(hrMax ?? 0, 120, ...hrs) + 5;
  let d = '', pen = false;
  bars.forEach((b, i) => { if (b.hr == null) { pen = false; return; } d += `${pen ? 'L' : 'M'}${((i + 0.5) * bw).toFixed(1)},${(HR - ((b.hr - lo) / (hi - lo)) * HR).toFixed(1)}`; pen = true; });
  const b = hover != null ? bars[hover] : undefined;
  return <figure className="skyline" onMouseLeave={() => setHover(null)}>
    <figcaption id={id}><b>Through the session</b>
      {b ? <span>{mmss(b.from * 30)}: load {(b.load * 2).toFixed(1)} a minute{b.dist ? `, ${Math.round(b.dist)} m` : ''}{b.hr ? `, ${Math.round(b.hr)} bpm` : ''}</span>
        : <span>body load a minute{hrs.length ? ', heart rate below' : ''}</span>}</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-labelledby={id} role="img" onMouseMove={e => {
      const r = e.currentTarget.getBoundingClientRect(), i = Math.floor(((e.clientX - r.left) / r.width) * slots); setHover(i < bars.length ? i : null); }}>
      {bars.map((x, i) => { const v = x.load * 2, h = Math.max(1.5, (v / max) * (H - 6));
        return <rect key={i} x={i * bw + bw * 0.1} width={bw * 0.8} y={H - h} height={h} rx={Math.min(3, bw * 0.2)} fill={EFFORT[loadZone(v)]} opacity={hover == null || hover === i ? 1 : 0.45} />; })}
    </svg>
    {d && <svg viewBox={`0 0 ${W} ${HR}`} preserveAspectRatio="none" className="hr-line" aria-hidden="true"><path d={d} vectorEffect="non-scaling-stroke" /></svg>}
    <div className="sky-axis"><span>0:00</span><span>{mmss(slots * step * 30)}</span></div>
  </figure>;
}

/** Half-dial for injury risk as a multiple of the usual. */
export function RiskDial({ value, raised, high, top, band }: { value: number; raised: number; high: number; top: number; band: string }) {
  const W = 260, c = W / 2, R = 104, max = Math.max(top, 2.5, value * 1.05);
  const at = (v: number) => 180 + 180 * Math.min(1, Math.max(0, v / max));
  const parts = [[0, raised, EFFORT[0]], [raised, high, EFFORT[2]], [high, max, EFFORT[4]]] as const;
  const [hx, hy] = polar(c, c, R - 22, at(value));
  return <svg className="riskdial" viewBox="0 0 260 152" role="img" aria-label={`Risk ${value.toFixed(1)} times the usual, ${band}`}>
    {parts.map(([a, b, col], i) => <path key={i} d={arc(c, c, R, at(a) + (i ? 1 : 0), at(b) - (i < 2 ? 1 : 0))} stroke={col} strokeWidth={20} fill="none" />)}
    <line x1={c} y1={c} x2={hx} y2={hy} className="needle" /><circle cx={c} cy={c} r={7} className="needle-hub" />
    <text x={c - R} y={c + 20} className="risk-tick" textAnchor="middle">0</text>
    <text x={polar(c, c, R + 18, at(1))[0]} y={polar(c, c, R + 18, at(1))[1]} className="risk-tick" textAnchor="middle">usual</text>
    <text x={c + R} y={c + 20} className="risk-tick" textAnchor="middle">{max.toFixed(1)}×</text>
  </svg>;
}
