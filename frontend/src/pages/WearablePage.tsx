import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { api, apiUrl } from '../lib/api';

type Status = {
  connected?: boolean; clock_synced?: boolean; transport_delay_ms?: number | null; dropped_samples?: number | null;
  gyro_calibrated?: boolean; accel_scale_calibrated?: boolean; rssi_dbm?: number | null;
  rates_hz?: Record<string, number>; expected_hz?: Record<string, number | null | undefined>;
  clock_offset?: { offset_ms: number; uncertainty_ms: number; samples: number } | null;
  battery?: { pct: number; volts: number | null; minutes_left: number | null; level: string } | null;
  gps?: { fix?: boolean; sat?: number; hdop?: number; filtered?: { speed_mps: number; distance_m: number; pos_sigma_m: number }; load?: GpsLoad | null };
  player_id?: number | null;
  wearer?: Wearer;
  imu?: { accel_cal_poses?: number; accel_calibrated?: boolean; player_load?: number; player_load_per_min?: number | null; stationary?: boolean; impacts?: number; peak_g?: number };
  heart_zones?: Zones | null;
  parts?: { imu?: boolean | null; magnetometer?: boolean | null; ecg?: boolean | null; gnss?: boolean | null };
  heart?: { bpm?: number | null; steady_bpm?: number | null; rmssd_ms?: number | null; quality?: number | null; reason?: string | null; electrodes?: 'on' | 'off' | null; glitches?: number | null };
};
type Zones = { seconds: number[] | null; trimp: number | null; hr_max: number | null; hr_max_from: 'tested' | 'age' | 'unknown'; recorded_s: number };
type GpsLoad = { high_speed_m: number; sprints: number; top_kmh: number; max_decel: number; energy_jkg: number; energy_kcal: number | null };
type Wearer = { name?: string; number?: number | null; mass_kg?: number; age?: number; hr_max?: number };
type Trace = { ok: boolean; fs?: number; values?: number[]; range?: [number, number]; beats?: number[]; lead_off?: boolean; glitches?: number; no_heartbeat?: boolean; rest_v?: number | null };

const DESIGN = { imu: 50, ecg: 5, gps: 5 };
const REASON: Record<string, string> = {
  electrode_off: 'an electrode is off the skin',
  flat_signal: 'no signal from the heart sensor',
  no_heartbeat_signal: 'no heartbeat reaches the vest: check the ECG board',
  ecg_supply_low: 'the ECG board gets too little power',
  noisy_ecg: 'too much interference for clean beats',
  too_few_beats: 'finding the first beats',
  ecg_stale: 'the ECG stopped arriving',
  no_ecg: 'waiting for the ECG',
};

/** Live chest ECG on a paper grid, with each detected beat marked. */
function EcgStrip({ trace }: { trace?: Trace }) {
  const W = 1000, H = 220, pad = 18;
  if (!trace?.ok || !trace.values?.length) return <div className="ecg-strip empty"><span>Waiting for the ECG</span></div>;
  // With an electrode off the AD8232 swings between its limits; drawing that is
  // noise, not a heart, so the strip says so instead.
  if (trace.lead_off) return <div className="ecg-strip empty off"><span><strong>Electrodes off</strong>Press the three pads onto the skin; the trace starts by itself.</span></div>;
  // Electrodes read "on" yet nothing heart-shaped arrives: the ECG board's
  // output is not reaching the ADC, or the board has lost power (its lead-off
  // pins then read "on" as well). Drawing the line would only show noise.
  // No heartbeat and the AD8232 output resting under ~1.2 V (half its
  // supply): the board gets well under 3 V and cannot amplify.
  if (trace.no_heartbeat && trace.rest_v != null && trace.rest_v < 1.2) return <div className="ecg-strip empty off"><span><strong>Heart sensor needs attention</strong>
    It is not getting enough power, so no heartbeat can be read. The Flash a vest page has the bench check.</span></div>;
  if (trace.no_heartbeat) return <div className="ecg-strip empty off"><span><strong>No heartbeat found</strong>
    Check the three chest pads are on firmly and the ECG cable is pushed fully in.</span></div>;
  const [lo, hi] = trace.range ?? [Math.min(...trace.values), Math.max(...trace.values)];
  const span = Math.max(hi - lo, 1), n = trace.values.length, secs = n / (trace.fs || 125);
  const x = (i: number) => (i / Math.max(n - 1, 1)) * W;
  const y = (v: number) => H - pad - ((Math.min(Math.max(v, lo), hi) - lo) / span) * (H - 2 * pad);
  const points = trace.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  return <div className={`ecg-strip ${trace.lead_off ? 'off' : ''}`}>
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Chest ECG, last ${secs.toFixed(0)} seconds, ${trace.beats?.length ?? 0} beats`}>
      {(trace.beats ?? []).map(b => <line key={b} x1={(b / secs) * W} x2={(b / secs) * W} y1={4} y2={12} className="beat" />)}
      <polyline points={points} className="trace" />
    </svg>
    <span className="ecg-scale">{secs.toFixed(0)} s</span>
  </div>;
}

// a few seconds or more means the relay is handing over samples it queued
// while this laptop was away; it settles once they are through
const delayText = (ms: number) => ms < 1500 ? 'receiving live' : `catching up, ${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s behind`;
const signal = (dbm?: number | null) => dbm == null ? '' : dbm >= -60 ? 'strong Wi-Fi' : dbm >= -72 ? 'good Wi-Fi' : 'weak Wi-Fi';

const HR_ZONES = [
  { label: '50-60%', colour: '#f0d3df' }, { label: '60-70%', colour: '#e0a2bd' }, { label: '70-80%', colour: '#ca7099' },
  { label: '80-90%', colour: '#ab3d70' }, { label: '90-100%', colour: '#74184a' },
];

/** Time in each heart-rate zone (share of the wearer's maximum) as one bar, with training load. */
function ZoneTime({ z }: { z?: Zones | null }) {
  if (!z || z.recorded_s < 1) return <><b className="num none">--</b><span>builds once the heart rate is read</span></>;
  if (!z.seconds || z.trimp == null) return <><b className="num none">--</b>
    <span>{Math.round(z.recorded_s / 60)} min of heart rate recorded. Add the wearer's age in the squad to place it in zones.</span></>;
  const s = z.seconds;
  return <div className="hr-zones">
    <div className="hz-bar" role="img" aria-label={HR_ZONES.map((h, i) => `${h.label} of maximum: ${Math.round(s[i])} s`).join(', ')}>
      {s.map((v, i) => v > 0 && <i key={i} style={{ flexGrow: v, background: HR_ZONES[i].colour }} title={`${HR_ZONES[i].label}: ${Math.round(v)} s`} />)}
    </div>
    <div className="hz-legend">{HR_ZONES.map((h, i) => <span key={h.label}><i style={{ background: h.colour }} />{h.label}<b className="num">{Math.round(s[i] / 60)}′</b></span>)}</div>
    <span>Training load {z.trimp.toFixed(0)}, of a maximum of {z.hr_max} bpm {z.hr_max_from === 'tested' ? 'from a test' : 'for their age'}</span>
  </div>;
}

/** Who wears the vest, from the squad list. Weight turns energy into kcal; age (or a tested maximum) sets the heart zones. */
function WearerCard({ vest, w }: { vest: number; w?: Wearer }) {
  if (!w?.name) return <p className="wearer-none">Nobody in the squad has vest {vest} yet. <Link to="/squad">Give it to a player</Link> to use
    their weight for energy and their age for heart-rate zones.</p>;
  const missing = [!w.mass_kg && 'weight', !w.age && !w.hr_max && 'age'].filter(Boolean);
  return <div className="wearer">
    <div className="wearer-who"><b>{w.name}</b>{w.number != null && <span className="num">#{w.number}</span>}</div>
    <dl>
      <div><dt>Weight</dt><dd className="num">{w.mass_kg ? `${w.mass_kg} kg` : '--'}</dd></div>
      <div><dt>Age</dt><dd className="num">{w.age ?? '--'}</dd></div>
      <div><dt>Maximum heart rate</dt><dd className="num">{w.hr_max ? `${w.hr_max} bpm, tested` : w.age ? `${Math.round(208 - 0.7 * w.age)} bpm, from age` : '--'}</dd></div>
    </dl>
    <Link className="btn ghost small" to="/squad">{missing.length ? `Add ${missing.join(' and ')}` : 'Edit in squad'}</Link>
  </div>;
}

const hoursMinutes = (m: number) => {
  const r = Math.round(m / 5) * 5;                     // battery estimates are not minute-precise
  return r >= 60 ? `${Math.floor(r / 60)} h${r % 60 ? ` ${r % 60} min` : ''}` : `${Math.max(5, r)} min`;
};


function Rate({ kind, got, want }: { kind: string; got?: number; want: number }) {
  const share = got == null ? 0 : Math.min(1, got / want);
  const tone = got == null ? 'off' : share >= 0.95 ? 'ok' : share >= 0.7 ? 'warn' : 'bad';
  return <div className="rate" title={`${kind}: ${got ?? 0} of ${want} per second arrive`}>
    <span>{kind}</span>
    <div className="rate-bar"><i className={tone} style={{ width: `${share * 100}%` }} /></div>
    <b className="num">{got == null ? 'none' : `${Math.round(share * 100)} %`}</b>
  </div>;
}

export const WearablePage = () => {
  const [s, setS] = useState<Status>({});
  const [trace, setTrace] = useState<Trace>();
  const [down, setDown] = useState(false);

  useEffect(() => {
    let live = true;
    const pull = () => api.wearableStatus().then(r => { if (live) { setS(r as Status); setDown(false); } }).catch(() => live && setDown(true));
    void pull();
    const t = window.setInterval(pull, 1000);
    return () => { live = false; window.clearInterval(t); };
  }, []);
  const on = Boolean(s.connected) && !down;
  useEffect(() => {
    if (!on) return;
    let live = true;
    const pull = () => fetch(apiUrl('/api/v1/wearables/ecg?seconds=5')).then(r => r.json()).then(tr => { if (live) setTrace(tr as Trace); }).catch(() => undefined);
    void pull();
    const t = window.setInterval(pull, 500);
    return () => { live = false; window.clearInterval(t); };
  }, [on]);

  const want = { imu: s.expected_hz?.imu || DESIGN.imu, ecg: s.expected_hz?.ecg || DESIGN.ecg, gps: s.expected_hz?.gps || DESIGN.gps };
  const poses = s.imu?.accel_cal_poses ?? 0;
  const h = s.heart ?? {};
  const electrodesOff = h.electrodes === 'off' || trace?.lead_off;

  const batteryText = s.battery ? `${Math.round(s.battery.pct)}%${s.battery.minutes_left != null ? `, ${hoursMinutes(s.battery.minutes_left)} left` : ''}` : 'on USB power';
  return <div className="page">
    <header className="page-header top"><h1>Vest readings</h1>
      <ul className="vest-status" aria-label="Vest status">
        <li className={on ? 'ok' : 'off'}><i />{on ? 'Live' : down ? 'App offline' : 'Not heard from'}</li>
        {on && <li><Glyph g="vest" size={14} />{batteryText}</li>}
        {on && s.rssi_dbm != null && <li><Glyph g="live" size={14} />{signal(s.rssi_dbm)}</li>}
        {on && s.transport_delay_ms != null && <li><Glyph g="runtime" size={14} />{delayText(s.transport_delay_ms)}</li>}
      </ul>
    </header>
    {!on && <div className="notice">
      {down ? 'The app is not running on this laptop.' : <>No vest data yet. Switch the vest on near Wi-Fi; readings appear within a few seconds. A new vest needs <Link to="/vest/setup">setting up</Link> first.</>}
    </div>}

    {on && <section className="panel heart-panel" aria-label="Heart">
      <div className="heart-figures">
        <div className="heart-now"><small>Heart rate</small>
          <b className="num">{h.bpm != null ? Math.round(h.bpm) : '--'}<i>bpm</i></b>
          <span>{h.bpm != null ? (h.steady_bpm != null ? `steady ${Math.round(h.steady_bpm)} bpm` : 'settling') : electrodesOff ? '' : REASON[h.reason ?? ''] ?? 'waiting for clean beats'}</span></div>
        <div><small>Variability</small><b className="num">{h.rmssd_ms != null ? Math.round(h.rmssd_ms) : '--'}<i>ms</i></b>
          <span>{h.rmssd_ms != null ? 'RMSSD, still' : 'measured when still for 30 s'}</span></div>
        <div><small>Electrodes</small><b className={`word ${electrodesOff ? 'state-bad' : h.electrodes === 'on' ? 'state-ok' : ''}`}>{electrodesOff ? 'Off' : h.electrodes === 'on' ? 'On' : '--'}</b>
          <span>{!electrodesOff && h.quality != null ? `${Math.round(h.quality * 100)} % clean beats` : ''}</span></div>
      </div>
      <EcgStrip trace={trace} />

    </section>}

    {on && <section className="panel session-load" aria-label="Session load">
      <div className="panel-head"><h2>Session load</h2><span className="muted">from the vest since it started</span></div>
      <div className="load-band">
        <div className="lb-item"><small>Body load</small>
          <b className="num">{s.imu?.player_load != null ? s.imu.player_load.toFixed(1) : '--'}</b>
          <span>{s.imu?.player_load_per_min != null ? `${s.imu.player_load_per_min.toFixed(1)} a minute` : "from the vest's accelerometer"}</span></div>
        <div className="lb-item"><small>Impacts</small>
          <b className="num">{s.imu?.impacts ?? 0}</b>
          <span>{s.imu?.peak_g ? `hardest ${s.imu.peak_g.toFixed(1)} g` : 'jolts of 5 g or more'}</span></div>
        <div className="lb-item"><small>Speed and distance</small>
          {s.gps?.filtered ? <><b className="num">{(s.gps.filtered.speed_mps * 3.6).toFixed(1)}<i> km/h</i></b>
            <span>{Math.round(s.gps.filtered.distance_m)} m, {s.gps.sat ?? 0} satellites</span></>
            : <><b className="num none">--</b><span>{s.parts?.gnss === false ? 'GPS not available' : 'GPS searching for satellites'}</span></>}</div>
        {s.gps?.load && s.gps.filtered && <>
          <div className="lb-item"><small>High-speed running</small>
            <b className="num">{s.gps.load.high_speed_m}<i> m</i></b>
            <span>{s.gps.load.sprints ? `${s.gps.load.sprints} ${s.gps.load.sprints === 1 ? 'sprint' : 'sprints'}, top ${s.gps.load.top_kmh} km/h` : `top ${s.gps.load.top_kmh} km/h`}</span></div>
          <div className="lb-item"><small>Energy</small>
            {s.gps.load.energy_kcal != null ? <b className="num">{s.gps.load.energy_kcal}<i> kcal</i></b> : <b className="num">{(s.gps.load.energy_jkg / 1000).toFixed(1)}<i> kJ/kg</i></b>}
            <span>{s.gps.load.energy_kcal != null ? `hardest braking ${s.gps.load.max_decel} m/s²` : "add the wearer's weight for kcal"}</span></div>
        </>}
        <div className="lb-item wide"><small>Heart-rate zones</small>
          <ZoneTime z={s.heart_zones} />
        </div>
      </div>
    </section>}

    <div className="vest-lower">
      {on && <section className="panel" aria-label="Signal">
        <div className="panel-head"><h2>Signal</h2></div>
        <div className="rates">
          <Rate kind="Movement" got={s.rates_hz?.imu} want={want.imu} />
          <Rate kind="Heart" got={s.rates_hz?.ecg} want={want.ecg} />
          {s.parts?.gnss === false ? <div className="rate"><span>GPS</span><div className="rate-bar"><i className="bad" style={{ width: '0%' }} /></div><b className="num">off</b></div>
            : <Rate kind="GPS" got={s.gps?.fix ? s.rates_hz?.gps : 0} want={want.gps} />}
          {(s.dropped_samples ?? 0) > 0 && <p className="muted" style={{ fontSize: 12.5, margin: 0 }}>{s.dropped_samples} {s.dropped_samples === 1 ? 'reading was' : 'readings were'} lost since the vest started.</p>}
        </div>
      </section>}
    <section className="panel" aria-label="Calibration">
      <div className="panel-head"><h2>Calibration</h2></div>
      <div className="cal-rows">
        <div className="cal-row"><Glyph g={s.gyro_calibrated ? 'check' : 'warn'} size={16} />
          <div><b>Gyroscope</b><span>{s.gyro_calibrated ? 'Offset measured while still; tracked as the vest warms up.' : 'Lay the vest flat and still for two seconds.'}</span></div></div>
        <div className="cal-row"><Glyph g={s.accel_scale_calibrated ? 'check' : 'warn'} size={16} />
          <div><b>Accelerometer</b><span>{s.accel_scale_calibrated ? 'Offset and scale fitted from resting poses.' : `Rest the pod still on each of its six faces for two seconds. ${poses} of 6 poses so far.`}</span>
            {!s.accel_scale_calibrated && <div className="poses" aria-hidden="true">{Array.from({ length: 6 }, (_, k) => <i key={k} className={k < poses ? 'got' : ''} />)}</div>}</div></div>
      </div>
    </section>
    <section className="panel" aria-label="Wearer">
      <div className="panel-head"><h2>Wearer</h2><span className="muted">vest {s.player_id ?? 1}</span></div>
      <WearerCard vest={s.player_id ?? 1} w={s.wearer} />
    </section>
    </div>
    <p className="muted" style={{ fontSize: 12 }}>Coaching measurements, not medical readings.</p>
  </div>;
};
