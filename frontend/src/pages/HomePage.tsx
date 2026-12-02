import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { physicalReport } from '../lib/physical';
import { Glyph, type GlyphName } from '../components/Glyph';
import { api, apiUrl } from '../lib/api';
import type { Analysis, AnalysisSummary } from '../lib/analysis';
import { clock, getAnalysis, listAnalyses, TEAM_HEX } from '../lib/analysis';
import { applySquad, getSquad, type Squad } from '../lib/squad';
import { EFFORT, loadZone, metres, mmss } from '../vest/effort';
import type { Risk, SessionFull, SessionRow, VestLive } from '../vest/types';
import { getJson } from '../vest/useVest';

type Board = 'speed' | 'rate' | 'hsr';

const BOARD: Record<Board, { label: string; unit: string }> = {
  speed: { label: 'Top speed', unit: 'km/h' }, rate: { label: 'Work rate', unit: 'm/min' }, hsr: { label: 'High speed', unit: 'm' },
};
const when = (s?: number) => (s ? new Date(s * 1000).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }) : '');
const DAY = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

function Leaders({ a }: { a: Analysis }) {
  const [board, setBoard] = useState<Board>('speed');
  const rows = useMemo(() => {
    // only players followed for a fair share of the clip, so a 3 s cameo never tops the table
    const minSeen = Math.min(60, a.match.duration_s * 0.3);
    const pool = a.players.filter(p => (p.team === 1 || p.team === 2) && p.observed_s >= minSeen);
    // the same cleaned figures as the match's Physical report, so both pages agree
    const phys = new Map(physicalReport(a).players.map(x => [x.id, x]));
    const value = (p: (typeof pool)[number]) => {
      const x = phys.get(p.id);
      return !x ? 0 : board === 'speed' ? x.top : board === 'rate' ? x.rate : x.highSpeed;
    };
    return pool.map(p => ({ p, v: value(p) })).filter(r => r.v > 0).sort((x, y) => y.v - x.v).slice(0, 6);
  }, [a, board]);
  const max = rows[0]?.v || 1;
  return <section className="tile leaders" aria-label="Leaders">
    <div className="panel-head"><h2>Leaders</h2>
      <div className="seg" role="group" aria-label="Measure">{(Object.keys(BOARD) as Board[]).map(k => <button key={k} aria-pressed={board === k} onClick={() => setBoard(k)}>{BOARD[k].label}</button>)}</div>
    </div>
    {!rows.length ? <div className="empty"><Glyph g="run" size={28} />Needs a calibrated pitch</div>
      : <ol className="leader-list">{rows.map((r, i) => <li key={r.p.id}>
        <span className="rank num">{i + 1}</span>
        <Link to={`/review/${a.id}?tab=players`} className="who"><i className="dot" style={{ background: TEAM_HEX[r.p.team] }} />{r.p.label}</Link>
        <span className="lead-bar" aria-hidden="true"><i style={{ width: `${(r.v / max) * 100}%`, background: TEAM_HEX[r.p.team] }} /></span>
        <b className="num">{r.v.toFixed(board === 'speed' ? 1 : 0)}<small>{BOARD[board].unit}</small></b>
      </li>)}</ol>}
  </section>;
}

/** The vest on its own: what it reads now, or the last session it recorded. */
function VestDoor({ live, last }: { live?: VestLive; last?: SessionFull }) {
  const on = Boolean(live?.connected), bins = (on && live!.timeline.length > 2 ? live!.timeline : last?.timeline ?? []).slice(-60);
  const max = Math.max(3, ...bins.map(b => b.load)), t = last?.totals, [d, u] = metres(t?.distance_m ?? 0);
  return <Link to="/vest" className="door vest-door">
    <div className="door-top"><span className="door-kind"><Glyph g="vest" size={18} />Training: vest only</span><span className={`onair ${on ? 'on' : ''}`}><i />{on ? 'live' : 'offline'}</span></div>
    <div className="door-fig">{on ? <>
      <span><b>{live!.now.bpm ?? '--'}</b>bpm</span><span><b>{live!.now.speed_kmh != null ? live!.now.speed_kmh.toFixed(1) : '--'}</b>km/h</span><span><b>{live!.totals.body_load.toFixed(1)}</b>load</span></>
      : t ? <><span><b>{mmss(t.duration_s)}</b>{when(last!.started_unix)}</span>{t.distance_m != null && <span><b>{d}</b>{u}</span>}<span><b>{t.body_load.toFixed(1)}</b>load</span></>
      : <p>GPS, heart and movement from one player, no camera needed.</p>}</div>
    <svg viewBox="0 0 600 110" preserveAspectRatio="none" aria-hidden="true">{Array.from({ length: 60 }, (_, i) => { const b = bins[i], h = b ? Math.max(3, (b.load / max) * 106) : 3;
      return <rect key={i} x={i * 10 + 1.5} width={7} y={110 - h} height={h} rx={2} fill={b ? EFFORT[loadZone(b.load * 2)] : 'currentColor'} opacity={b ? 1 : 0.12} />; })}</svg>
    <span className="door-go">Open the vest <Glyph g="fwd" size={15} /></span>
  </Link>;
}

function MatchDoor({ s, a, vestOn }: { s?: AnalysisSummary; a?: Analysis; vestOn: boolean }) {
  const p1 = a?.possession.team1_pct, p2 = a?.possession.team2_pct;
  return <div className="door match-door">
    {s?.has_video && <img src={apiUrl(`/api/v1/analyses/${s.id}/thumb`)} alt="" />}
    <div className="door-top"><span className="door-kind"><Glyph g="camera" size={18} />Match: camera and vest</span><Link to="/live" className="door-live">{vestOn ? 'Go live with vest' : 'Go live'}</Link></div>
    <div className="door-bottom">
      {s ? <><h2>{s.name}</h2>
        {p1 != null && p2 != null && a && <div className="door-ctrl"><span>{a.teams['1'].name} {Math.round(p1)}%</span><i aria-hidden="true"><em style={{ width: `${p1}%`, background: TEAM_HEX[1] }} /><em style={{ width: `${p2}%`, background: TEAM_HEX[2] }} /></i><span>{Math.round(p2)}% {a.teams['2'].name}</span></div>}
        <div className="door-act"><Link className="btn light" to={`/review/${s.id}`}><Glyph g="play" size={13} />Open match, {clock(s.duration_s)}</Link><Link className="btn clear" to="/ingest">Add footage</Link></div></>
        : <><h2>No matches yet</h2><div className="door-act"><Link className="btn light" to="/ingest">Add footage</Link></div></>}
    </div>
  </div>;
}

function Week({ risk }: { risk?: Risk }) {
  if (!risk) return null;
  const max = Math.max(5, ...risk.days.map(d => d.km)), inj = risk.injury, total = risk.days.reduce((a, d) => a + d.km, 0);
  return <section className="tile home-week" aria-label="This week">
    <h2>This week</h2>
    <div className="wk">{risk.days.map((d, i) => <span key={d.date} title={`${d.date}: ${d.km.toFixed(1)} km`}><i><em style={{ height: `${(d.km / max) * 100}%`, background: EFFORT[d.effort ? Math.min(4, Math.floor(d.effort * 4.99)) : 1] }} /></i>{i === 6 ? 'now' : DAY[new Date(`${d.date}T12:00`).getDay()]}</span>)}</div>
    <div className="wk-foot"><span><b>{total.toFixed(1)}</b>km</span>
      <Link to="/vest/risk"><b className={inj.available ? inj.band : ''}>{inj.available ? `${inj.times_usual!.toFixed(1)}×` : '--'}</b>injury risk</Link></div>
  </section>;
}

export const HomePage = () => {
  const [calibs, setCalibs] = useState<unknown[]>();
  const [cams, setCams] = useState<unknown[]>();
  const [vest, setVest] = useState<VestLive>();
  const [teams, setTeams] = useState<{ calibrated?: boolean }>();
  const [squad, setSquad] = useState<Squad | null>();
  const [recent, setRecent] = useState<AnalysisSummary[]>();
  const [latest, setLatest] = useState<Analysis>();
  const [last, setLast] = useState<SessionFull>();
  const [risk, setRisk] = useState<Risk>();
  const [down, setDown] = useState(false);
  useEffect(() => {
    api.health().then(() => setDown(false)).catch(() => setDown(true));
    fetch(apiUrl('/api/v1/calibrations')).then(r => r.json()).then(setCalibs).catch(() => setCalibs([]));
    api.cameras().then(setCams).catch(() => setCams([]));
    api.teamProfiles().then(t => setTeams(t as { calibrated?: boolean })).catch(() => setTeams({}));
    getSquad().then(setSquad);
    listAnalyses().then(setRecent).catch(() => setRecent([]));
    getJson<SessionRow[]>('/api/v1/vest/sessions').then(r => r[0] && getJson<SessionFull>(`/api/v1/vest/sessions/${r[0].id}`).then(setLast)).catch(() => undefined);
    getJson<Risk>('/api/v1/vest/risk').then(setRisk).catch(() => undefined);
    const pull = () => getJson<VestLive>('/api/v1/vest/live?since=1e12').then(setVest).catch(() => setVest(undefined));
    void pull(); const t = window.setInterval(() => void pull(), 1000);
    return () => window.clearInterval(t);
  }, []);
  useEffect(() => {
    if (!recent?.length || squad === undefined) return;
    getAnalysis(recent[0].id).then(a => setLatest(applySquad(a, squad))).catch(() => setLatest(undefined));
  }, [recent, squad]);
  const ready: [string, GlyphName, string, boolean][] = [
    ['/setup/cameras', 'camera', 'Camera', Boolean(cams?.length)], ['/setup/pitch', 'pitch', 'Pitch', Boolean(calibs?.length)],
    ['/setup/kits', 'kits', 'Kits', Boolean(teams?.calibrated)], ['/squad', 'squad', 'Squad', Boolean(squad?.players.length)], ['/vest', 'vest', 'Vest', Boolean(vest?.connected)],
  ];
  return <div className="page home">
    <div className="top"><h1>Today</h1>
      <ul className="ready" aria-label="Ready for the session">{ready.map(([to, g, label, ok]) => <li key={label}><Link to={to} className={ok ? 'ok' : ''}><Glyph g={g} size={16} />{label}{ok && <Glyph g="check" size={13} />}</Link></li>)}</ul></div>
    {down && <p className="notice bad">The app service is not running on this laptop.</p>}
    <div className="doors"><VestDoor live={vest} last={last} /><MatchDoor s={recent?.[0]} a={latest} vestOn={Boolean(vest?.connected)} /></div>
    <div className="home-low"><Week risk={risk} />{latest?.quality.metric && <Leaders a={latest} />}
      {recent && recent.length > 1 && <section className="tile home-more" aria-label="Earlier matches"><div className="panel-head"><h2>Earlier matches</h2><Link className="link-btn" to="/review">All</Link></div>
        {recent.slice(1, 4).map(r => <Link key={r.id} to={`/review/${r.id}`} className="more-row">{r.has_video && <img src={apiUrl(`/api/v1/analyses/${r.id}/thumb`)} alt="" loading="lazy" />}<span><b>{r.name}</b>{clock(r.duration_s)}</span></Link>)}</section>}
    </div>
  </div>;
};
