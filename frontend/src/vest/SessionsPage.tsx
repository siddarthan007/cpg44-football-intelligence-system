import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { apiUrl } from '../lib/api';
import { EffortBars, Skyline, ZoneStrip } from './Dials';
import { EFFORT, HEART_NAME, SPEED_NAME, metres, mmss } from './effort';
import { FieldMap } from './FieldMap';
import type { SessionFull, SessionRow } from './types';
import { getJson, sendJson } from './useVest';

const day = (u: number) => new Date(u * 1000).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
const hour = (u: number) => new Date(u * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

export const SessionsPage = () => {
  const [rows, setRows] = useState<SessionRow[]>();
  useEffect(() => { getJson<SessionRow[]>('/api/v1/vest/sessions').then(setRows).catch(() => setRows([])); }, []);
  if (!rows) return <progress className="spinner" aria-label="Loading" />;
  if (!rows.length) return <div className="vest-wait"><Glyph g="run" size={40} /><h2>No sessions yet</h2><p className="muted">Start one on the Live page. It is kept here when you finish.</p><Link className="btn" to="/vest">Go live</Link></div>;
  const max = Math.max(1, ...rows.map(r => r.totals.body_load));
  return <section className="tile sessions" aria-label="Sessions">
    {rows.map(r => { const t = r.totals, [d, u] = metres(t.distance_m ?? 0);
      return <Link key={r.id} to={`/vest/sessions/${r.id}`} className="srow">
        <span className="sdate"><b>{day(r.started_unix)}</b>{hour(r.started_unix)}</span>
        <span className="sname"><b>{r.name ?? 'Session'}</b>{r.player ?? `Vest ${r.player_id ?? ''}`}</span>
        <span className="sload"><span className="sbar"><i style={{ width: `${(t.body_load / max) * 100}%` }} /></span><b>{t.body_load.toFixed(t.body_load < 100 ? 1 : 0)}</b><small>load</small></span>
        <span className="snum"><b>{mmss(t.duration_s)}</b>time</span>
        <span className="snum"><b>{t.distance_m != null ? d : '--'}</b>{t.distance_m != null ? u : 'no GPS'}</span>
        <span className="snum"><b>{t.hr_avg ?? '--'}</b>bpm</span>
        <span className="sfeel">{r.rpe != null ? <i style={{ background: EFFORT[Math.min(4, Math.floor(r.rpe / 2.01))] }}>{r.rpe}</i> : <small>rate it</small>}</span>
      </Link>; })}
  </section>;
};

function Effort({ rpe, onPick }: { rpe: number | null; onPick: (v: number) => void }) {
  const words = ['Rest', 'Very easy', 'Easy', 'Moderate', 'Somewhat hard', 'Hard', 'Hard', 'Very hard', 'Very hard', 'Very hard', 'Maximum'];
  return <div className="effort-pick"><b>How hard was it?</b>
    <div role="radiogroup" aria-label="Effort from 0 to 10">{Array.from({ length: 11 }, (_, i) => <button key={i} role="radio" aria-checked={rpe === i} title={words[i]}
      style={{ background: rpe === i ? EFFORT[Math.min(4, Math.floor(i / 2.01))] : undefined, color: rpe === i && i > 6 ? '#fff' : undefined }} onClick={() => onPick(i)}>{i}</button>)}</div>
    <span>{rpe != null ? words[rpe] : 'used for the weekly load'}</span></div>;
}

export const SessionPageVest = () => {
  const { id = '' } = useParams();
  const nav = useNavigate();
  const [s, setS] = useState<SessionFull>();
  const [gone, setGone] = useState(false);
  useEffect(() => { getJson<SessionFull>(`/api/v1/vest/sessions/${id}`).then(setS).catch(() => setGone(true)); }, [id]);
  if (gone) return <div className="vest-wait"><h2>This session is no longer here</h2><Link className="btn" to="/vest/sessions">All sessions</Link></div>;
  if (!s) return <progress className="spinner" aria-label="Loading" />;
  const t = s.totals, [d, u] = metres(t.distance_m ?? 0);
  const rate = (rpe: number) => sendJson<SessionFull>('PATCH', `/api/v1/vest/sessions/${id}`, { rpe }).then(setS).catch(() => undefined);
  const remove = () => { if (window.confirm('Remove this session from the list?')) void sendJson('DELETE', `/api/v1/vest/sessions/${id}`).then(() => nav('/vest/sessions')); };
  const csv = () => {
    const head = 'second,latitude,longitude,speed_kmh,heart_rate\n', body = s.trail.map(p => [p[0], p[1], p[2], (p[3] * 3.6).toFixed(1), p[4] ?? ''].join(',')).join('\n');
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([head + body], { type: 'text/csv' })); a.download = `session-${id}.csv`; a.click(); URL.revokeObjectURL(a.href);
  };
  const facts: [string, string, string][] = [
    [mmss(t.duration_s), '', 'time'], ...(t.distance_m != null ? [[d, u, 'distance'], [`${t.top_kmh}`, 'km/h', 'top speed'], [`${Math.round(t.high_speed_m ?? 0)}`, 'm', 'high speed'], [`${t.sprints}`, '', 'sprints']] as [string, string, string][] : []),
    [t.body_load.toFixed(1), '', 'body load'], [`${t.hr_avg ?? '--'}`, 'bpm', 'average'], [`${s.heart_zones.trimp ?? '--'}`, '', 'heart load'],
    ...(t.energy_kcal != null ? [[`${t.energy_kcal}`, 'kcal', 'energy']] as [string, string, string][] : []), [`${t.jumps}`, '', 'jumps'], [`${t.impacts.reduce((a, b) => a + b, 0)}`, '', 'impacts'],
  ];
  return <>
    <div className="sess-head"><div><Link to="/vest/sessions" className="back"><Glyph g="back" size={14} />Sessions</Link><h2>{s.name ?? 'Session'}</h2><span className="muted">{day(s.started_unix)}, {hour(s.started_unix)}</span></div>
      <Effort rpe={s.rpe ?? null} onPick={v => void rate(v)} />
      <div className="sess-act">{s.trail.length > 0 && <button className="btn ghost small" onClick={csv}>Download path</button>}<a className="btn ghost small" href={apiUrl(`/api/v1/vest/sessions/${id}`)} download={`session-${id}.json`}>Download all</a><button className="btn ghost small" onClick={remove}>Remove</button></div></div>
    <ul className="sfacts">{facts.map(([v, unit, l]) => <li key={l}><b>{v}<i>{unit}</i></b>{l}</li>)}</ul>
    <div className="vgrid review">
      {s.trail.length > 1 && <section className="tile map" aria-label="Path"><FieldMap trail={s.trail} live={false} /></section>}
      <section className="tile sky"><Skyline bins={s.timeline} hrMax={s.heart_zones.hr_max} /></section>
      <section className="tile zones"><h2>Speed</h2><ZoneStrip values={t.zone_m} names={SPEED_NAME} fmt={x => `${Math.round(x)} m`} empty="no GPS in this session" />
        <h2>Heart</h2><ZoneStrip values={s.heart_zones.seconds} names={HEART_NAME} fmt={mmss} empty="no heart-rate zones in this session" /></section>
      <section className="tile body"><h2>Efforts</h2><EffortBars acc={t.acc_bands} dec={t.dec_bands} /></section>
    </div>
  </>;
};
