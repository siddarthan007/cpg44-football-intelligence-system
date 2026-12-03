import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { RiskDial } from './Dials';
import { EFFORT } from './effort';
import type { DayLoad, Injury, Risk } from './types';
import { getJson, sendJson } from './useVest';
import { useVestContext } from './VestPage';

const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
type Field = 'km' | 'fast_km' | 'sprint_km' | 'effort';
const FIELDS: { k: Field; label: string; max: number; step: number; show: (v: number) => string }[] = [
  { k: 'km', label: 'Distance', max: 20, step: 0.5, show: v => `${v.toFixed(1)} km` },
  { k: 'fast_km', label: 'Fast running', max: 6, step: 0.1, show: v => `${v.toFixed(1)} km` },
  { k: 'sprint_km', label: 'Sprinting', max: 1.5, step: 0.05, show: v => `${Math.round(v * 1000)} m` },
  { k: 'effort', label: 'Effort', max: 1, step: 0.1, show: v => `${Math.round(v * 10)} / 10` },
];
const WORD = { usual: 'Usual', raised: 'Raised', high: 'High' } as const;

/** The last seven days as columns; pick one and move its bars to see what a different week would do. */
export const RiskPage = () => {
  const { live } = useVestContext();
  const vest = live?.player_id ?? 1;
  const [risk, setRisk] = useState<Risk>();
  const [days, setDays] = useState<DayLoad[]>();
  const [planned, setPlanned] = useState<Injury>();
  const [pick, setPick] = useState(6);
  const [touched, setTouched] = useState(false);
  useEffect(() => { getJson<Risk>(`/api/v1/vest/risk?vest=${vest}`).then(r => { setRisk(r); setDays(r.days); setTouched(false); setPlanned(undefined); }).catch(() => setRisk(undefined)); }, [vest]);
  useEffect(() => {
    if (!touched || !days) return;
    const t = window.setTimeout(() => { sendJson<Injury>('POST', '/api/v1/vest/plan', { days }).then(setPlanned).catch(() => undefined); }, 150);
    return () => window.clearTimeout(t);
  }, [days, touched]);
  if (!risk || !days) return <progress className="spinner" aria-label="Loading" />;
  const inj = touched ? planned ?? risk.injury : risk.injury;
  const set = (k: Field, v: number) => {
    setTouched(true);
    setDays(days.map((d, i) => { if (i !== pick) return d; const n = { ...d, [k]: v };
      n.sessions = n.km > 0 || n.effort > 0 ? Math.max(1, d.sessions) : 0; n.fast_km = Math.min(n.fast_km, n.km); n.sprint_km = Math.min(n.sprint_km, n.km); return n; }));
  };
  const maxKm = Math.max(8, ...days.map(d => d.km)), p = days[pick], so = risk.soreness;
  return <div className="riskgrid">
    <section className="tile riskcard" aria-label="Injury risk">
      <h2>{touched ? 'If the week went like this' : 'Injury risk today'}</h2>
      {inj.available ? <><RiskDial value={inj.times_usual!} raised={inj.scale!.raised} high={inj.scale!.high} top={inj.scale!.top} band={inj.band!} />
        <p className={`risk-word ${inj.band}`}><b>{inj.times_usual!.toFixed(1)}× usual</b>{WORD[inj.band!]}</p>
        {inj.drivers!.length > 0 && <ul className="drivers">{inj.drivers!.map(d => <li key={d}>{d}</li>)}</ul>}</>
        : <div className="risk-empty"><b>--</b><span>{inj.reason}</span><small>Move the bars on the right to try a week.</small></div>}
      <details className="fine"><summary>How this is worked out</summary>
        <p>A model trained on seven years of training logs from 74 runners (583 injuries). On runners it had not seen it ranked a risky week above a safe one 64% of the time. It is a cue for the coach, not a diagnosis, and it has not yet been checked on footballers.</p></details>
    </section>

    <section className="tile week" aria-label="The last seven days">
      <div className="panel-head"><h2>Last seven days</h2>{touched && <button className="btn ghost small" onClick={() => { setDays(risk.days); setTouched(false); setPlanned(undefined); }}>Back to recorded</button>}</div>
      <div className="weekcols">{days.map((d, i) => <button key={d.date} aria-pressed={pick === i} onClick={() => setPick(i)} aria-label={`${d.date}: ${d.km.toFixed(1)} km`}>
        <b>{d.km ? d.km.toFixed(1) : ''}</b>
        <span className="col"><i style={{ height: `${(d.km / maxKm) * 100}%`, background: EFFORT[d.effort ? Math.min(4, Math.floor(d.effort * 4.99)) : 1] }} /></span>
        <small>{i === 6 ? 'Today' : DAY[new Date(`${d.date}T12:00`).getDay()]}</small></button>)}</div>
      <div className="sliders">{FIELDS.map(f => <label key={f.k}><span>{f.label}</span>
        <input type="range" min={0} max={f.max} step={f.step} value={Math.min(p[f.k], f.max)} onChange={e => set(f.k, Number(e.target.value))} style={{ ['--fill' as string]: `${(Math.min(p[f.k], f.max) / f.max) * 100}%` }} />
        <b>{f.show(p[f.k])}</b></label>)}</div>
    </section>

    <section className="tile sore" aria-label="Soreness tomorrow">
      <h2>Soreness tomorrow</h2>
      {so.available ? <><div className="sorebar"><i style={{ width: `${Math.min(100, so.chance! * 100 / 0.5)}%`, background: so.chance! > so.usual! * 1.4 ? EFFORT[4] : so.chance! > so.usual! ? EFFORT[2] : EFFORT[0] }} /><em style={{ left: `${(so.usual! * 100) / 0.5}%` }} /></div>
        <p><b>{Math.round(so.chance! * 100)}%</b><span className="muted">usual {Math.round(so.usual! * 100)}%</span></p></>
        : <div className="sore-empty"><span className="steps8" aria-hidden="true">{Array.from({ length: so.need ?? 8 }, (_, i) => <i key={i} className={i < (so.have ?? 0) ? 'on' : ''} />)}</span>
          <span className="muted">{so.have ?? 0} of {so.need ?? 8} sessions in four weeks</span></div>}
      <details className="fine"><summary>How this is worked out</summary><p>Trained on two elite football teams over one season and tested on the next (8,928 player days, 61% ranking accuracy). It compares this week with the player&apos;s own last four weeks.</p></details>
      <Link className="btn ghost small" to="/vest/sessions">Sessions</Link>
    </section>
  </div>;
};
