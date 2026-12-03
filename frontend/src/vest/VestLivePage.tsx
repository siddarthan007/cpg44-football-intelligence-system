import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { Dial, EffortBars, FillRing, GBall, Skyline, ZoneStrip } from './Dials';
import { EFFORT, HEART_FROM, HEART_NAME, SPEED_FROM, SPEED_NAME, loadZone, metres, mmss } from './effort';
import { EcgStrip, type Trace } from './EcgStrip';
import { FieldMap } from './FieldMap';
import type { Risk, SessionRow, VestLive } from './types';
import { getJson, sendJson } from './useVest';
import { useVestContext } from './VestPage';

const WHY_NO_HR: Record<string, string> = {
  electrode_off: 'pads off', flat_signal: 'no signal', no_heartbeat_signal: 'no heartbeat found', ecg_supply_low: 'sensor needs attention',
  noisy_ecg: 'too much movement', too_few_beats: 'finding beats', ecg_stale: 'signal lost', no_ecg: 'waiting',
};

/** At most two short cues, each from a measured change. */
function cues(v: VestLive): { tone: number; text: string }[] {
  const out: { tone: number; text: string }[] = [];
  if (v.now.imu_fault) out.push({ tone: 4, text: v.now.imu_missing ? 'Motion sensor not found: check its wires' : 'Motion sensor not working: check its wires' });
  if (v.now.gps_wander) out.push({ tone: 2, text: 'GPS is not steady here: path and speed wait. Go under open sky' });
  else if (v.now.gps_weak) out.push({ tone: 2, text: 'Few satellites: speed is rough' });
  if (v.now.imu_fault) return out;
  const t = v.timeline, max = v.heart_zones.hr_max;
  if (t.length >= 10) {
    const mean = t.reduce((a, b) => a + b.load, 0) / t.length, last = t.slice(-4).reduce((a, b) => a + b.load, 0) / 4;
    if (mean > 0.5 && last > 1.4 * mean) out.push({ tone: 3, text: 'Load is climbing' });
    if (mean > 0.5 && last < 0.5 * mean) out.push({ tone: 0, text: 'Easing off' });
    if (max && v.now.bpm && v.now.bpm > 0.8 * max && last < 0.6 * mean) out.push({ tone: 4, text: 'Heart still high at low effort' });
  }
  if ((v.totals.dec_bands?.[2] ?? 0) >= 10) out.push({ tone: 3, text: `${v.totals.dec_bands![2]} hard stops` });
  return out.slice(0, 2);
}

function SessionBar({ v }: { v: VestLive }) {
  const nav = useNavigate();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string>();
  const [, tick] = useState(0);
  useEffect(() => { const t = window.setInterval(() => tick(n => n + 1), 1000); return () => window.clearInterval(t); }, []);
  const start = async () => { setBusy(true); setNote(undefined); try { await sendJson('POST', '/api/v1/vest/session/start', { name }); setName(''); } catch (e) { setNote((e as Error).message); } finally { setBusy(false); } };
  const stop = async () => {
    setBusy(true);
    try {
      const r = await sendJson<{ saved: boolean; reason?: string; session: { id: string } }>('POST', '/api/v1/vest/session/stop');
      if (r.saved) nav(`/vest/sessions/${r.session.id}`); else setNote(r.reason);
    } catch (e) { setNote((e as Error).message); } finally { setBusy(false); }
  };
  const running = v.session.running;
  return <div className={`sessionbar ${running ? 'running' : ''}`}>
    {running ? <>
      <time className="clock" aria-label="Session time">{mmss(Date.now() / 1000 - (v.session.started_unix ?? 0))}</time>
      <b>{v.session.name ?? 'Session'}</b>
      <button className="btn stop" disabled={busy} onClick={() => void stop()}>Finish</button>
    </> : <>
      <input value={name} onChange={e => setName(e.target.value)} placeholder="Session name" maxLength={40} aria-label="Session name" />
      <button className="btn go" disabled={busy || !v.connected} onClick={() => void start()}><Glyph g="play" size={14} />Start session</button>
    </>}
    {note && <span className="muted" role="status">{note}</span>}
  </div>;
}

export const VestLivePage = () => {
  const { live: v, trail, error } = useVestContext();
  const [trace, setTrace] = useState<Trace>();
  const [past, setPast] = useState<SessionRow[]>([]);
  const [risk, setRisk] = useState<Risk>();
  const connected = Boolean(v?.connected), vest = v?.player_id ?? 1;
  useEffect(() => {
    if (!connected) return;
    let on = true;
    const pull = () => getJson<Trace>('/api/v1/wearables/ecg?seconds=5').then(t => { if (on) setTrace(t); }).catch(() => undefined);
    void pull(); const t = window.setInterval(() => void pull(), 500);
    return () => { on = false; window.clearInterval(t); };
  }, [connected]);
  useEffect(() => {
    getJson<SessionRow[]>(`/api/v1/vest/sessions?vest=${vest}`).then(setPast).catch(() => setPast([]));
    getJson<Risk>(`/api/v1/vest/risk?vest=${vest}`).then(setRisk).catch(() => setRisk(undefined));
  }, [vest, v?.session.id]);
  const usual = useMemo(() => { const l = past.slice(0, 8).map(s => s.totals.body_load).filter(x => x > 0); return l.length >= 3 ? l.reduce((a, b) => a + b, 0) / l.length : null; }, [past]);

  if (!v) return <div className="vest-wait">{error ? <><Glyph g="vest" size={40} /><h2>The vest reader is not running</h2><p className="muted">Start the app on this laptop, then switch the vest on.</p></> : <progress className="spinner" aria-label="Connecting" />}</div>;

  const T = v.totals, max = v.heart_zones.hr_max, n = v.now, hasGps = T.distance_m != null;
  const [dist, distUnit] = metres(T.distance_m ?? 0);
  const speedZones = SPEED_FROM.map((from, i) => ({ from, colour: EFFORT[i] }));
  const heartZones = max ? [{ from: 40, colour: 'var(--line-2)' }, ...HEART_FROM.map((f, i) => ({ from: f * max, colour: EFFORT[i] }))] : undefined;
  const powerZones = [0, 10, 20, 35, 55].map((from, i) => ({ from, colour: EFFORT[i] }));
  const inj = risk?.injury;
  return <>
    <div className="vest-strip"><SessionBar v={v} />
      <ul className="cues">{cues(v).map(c => <li key={c.text}><i style={{ background: EFFORT[c.tone] }} />{c.text}</li>)}</ul>
    </div>

    <div className="vgrid">
      <section className="tile map" aria-label="Live location">
        <FieldMap trail={trail} position={n.position} satellites={n.satellites} offline={!v.connected}>
          {hasGps && <div className="map-figures"><span><b>{dist}</b>{distUnit}</span><span><b>{T.sprints ?? 0}</b>{T.sprints === 1 ? 'sprint' : 'sprints'}</span><span><b>{Math.round(T.high_speed_m ?? 0)}</b>m fast</span></div>}
        </FieldMap>
      </section>

      <section className="tile heart" aria-label="Heart">
        <div className="heart-top">
          <Dial size="l" value={n.bpm} min={40} max={max ?? 200} zones={heartZones} mark={T.hr_max} label="Heart rate" unit="bpm"
            sub={n.bpm == null ? WHY_NO_HR[n.hr_reason ?? ''] ?? 'waiting for a clean beat' : max ? `${Math.round((n.bpm / max) * 100)}% of maximum` : undefined} />
          <dl><div><dt>Average</dt><dd>{T.hr_avg ?? '--'}</dd></div><div><dt>Highest</dt><dd>{T.hr_max ?? '--'}</dd></div>
            <div><dt>Variability</dt><dd>{n.rmssd_ms != null ? <>{Math.round(n.rmssd_ms)}<small>ms</small></> : '--'}</dd></div></dl>
        </div>
        <EcgStrip trace={trace} />
      </section>

      <section className="tile dials" aria-label="Right now">
        <Dial value={n.speed_kmh} max={36} zones={speedZones} mark={T.top_kmh} label="Speed" unit="km/h" digits={1} sub={T.top_kmh ? `top ${T.top_kmh}` : 'needs a GPS fix'} />
        <Dial value={n.power_wkg} max={70} zones={powerZones} label="Power" unit="W/kg" sub={T.energy_kcal != null ? `${T.energy_kcal} kcal so far` : hasGps ? 'add weight for kcal' : 'needs a GPS fix'} />
        <Dial value={n.load_rate} max={18} zones={[0, 3, 6, 9, 13].map((from, i) => ({ from, colour: EFFORT[i] }))} label="Intensity" unit="load a minute" digits={1}
          sub={n.load_rate == null ? 'starting' : ['resting', 'easy', 'steady', 'hard', 'very hard'][loadZone(n.load_rate)]} />
        <GBall g={v.connected && n.accel_g ? n.accel_g : undefined} trace={v.accel_trace} />
        <FillRing value={T.body_load} usual={usual} label="Body load" unit="this session" digits={T.body_load < 100 ? 1 : 0} />
        <Link to="/vest/risk" className="riskmini"><b>Injury risk</b>
          {inj?.available ? <><span className={`riskval ${inj.band}`}>{inj.times_usual!.toFixed(1)}<i>× usual</i></span>
            <span className="riskbar"><i style={{ left: `${Math.min(100, (inj.times_usual! / inj.scale!.top) * 100)}%` }} /></span></>
            : <><span className="riskval none">--</span><span className="muted">builds with saved sessions</span></>}
        </Link>
      </section>

      <section className="tile sky"><Skyline bins={v.timeline} hrMax={max} /></section>

      <section className="tile zones" aria-label="Time in zones">
        <h2>Speed</h2><ZoneStrip values={T.zone_m} names={SPEED_NAME} fmt={x => `${Math.round(x)} m`} empty="fills once GPS has a fix" />
        <h2>Heart</h2><ZoneStrip values={v.heart_zones.seconds} names={HEART_NAME} fmt={mmss} empty={max ? 'fills with the heart rate' : 'add age in Squad to see zones'} />
      </section>

      <section className="tile body" aria-label="Body">
        <h2>Efforts</h2><EffortBars acc={T.acc_bands} dec={T.dec_bands} />
        <ul className="counts">
          <li><b>{T.steps}</b>steps{n.cadence ? <i>{n.cadence} a minute</i> : null}</li>
          <li><b>{T.jumps}</b>{T.jumps === 1 ? 'jump' : 'jumps'}{T.best_jump_m ? <i>best {Math.round(T.best_jump_m * 100)} cm</i> : null}</li>
          <li><b>{T.impacts.reduce((a, b) => a + b, 0)}</b>impacts<i>hardest {T.peak_g} g</i></li>
        </ul>
      </section>
    </div>
  </>;
};
