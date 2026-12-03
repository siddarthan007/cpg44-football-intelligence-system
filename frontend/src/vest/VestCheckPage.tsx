import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { getJson, sendJson } from './useVest';
import type { Wearer } from './types';

type Status = {
  connected?: boolean; gyro_calibrated?: boolean; accel_scale_calibrated?: boolean; transport_delay_ms?: number | null; dropped_samples?: number | null;
  rates_hz?: Record<string, number>; expected_hz?: Record<string, number | null | undefined>; gps?: { fix?: boolean }; parts?: { gnss?: boolean | null }; battery?: { pct: number; volts: number; charging: boolean; ohm: number } | null;
  imu?: { accel_cal_poses?: number; fault?: boolean; missing?: boolean }; player_id?: number | null; wearer?: Wearer;
};
const DESIGN = { imu: 50, ecg: 5, gps: 5 };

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

function Rate({ kind, got, want, off }: { kind: string; got?: number; want: number; off?: string }) {
  const share = got == null ? 0 : Math.min(1, got / want);
  const tone = got == null ? 'off' : share >= 0.95 ? 'ok' : share >= 0.7 ? 'warn' : 'bad';
  return <div className="rate"><span>{kind}</span><div className="rate-bar"><i className={tone} style={{ width: `${share * 100}%` }} /></div><b>{off ?? (got == null ? 'none' : `${Math.round(share * 100)}%`)}</b></div>;
}

/** The voltage the app sees; a meter reading at the cell takes out the divider's tolerance. */
function Battery({ b }: { b: NonNullable<Status['battery']> }) {
  const [volts, setVolts] = useState('');
  const [note, setNote] = useState('');
  const fit = () => sendJson('POST', '/api/v1/vest/battery/meter', { volts: Number(volts) }).then(() => { setNote('Matched'); setVolts(''); }).catch((e: Error) => setNote(e.message));
  return <div className="batt-check"><b>{Math.round(b.pct)}%</b><span>{b.charging ? 'charging' : 'on battery'}, {b.volts.toFixed(2)} V</span>
    <form onSubmit={e => { e.preventDefault(); void fit(); }}><label>Multimeter at the battery<input type="number" step={0.01} min={3} max={4.4} value={volts} onChange={e => setVolts(e.target.value)} placeholder="V" /></label><button className="btn ghost small" disabled={!volts}>Match</button><span className="muted" role="status">{note}</span></form></div>;
}

/** Is the vest sending everything, is it calibrated, and who wears it. */
export const VestCheckPage = () => {
  const [s, setS] = useState<Status>({});
  useEffect(() => {
    let on = true;
    const pull = () => getJson<Status>('/api/v1/wearables/status').then(r => { if (on) setS(r); }).catch(() => { if (on) setS({}); });
    void pull(); const t = window.setInterval(() => void pull(), 1000);
    return () => { on = false; window.clearInterval(t); };
  }, []);
  const want = { imu: s.expected_hz?.imu || DESIGN.imu, ecg: s.expected_hz?.ecg || DESIGN.ecg, gps: s.expected_hz?.gps || DESIGN.gps };
  const poses = s.imu?.accel_cal_poses ?? 0;
  if (!s.connected) return <div className="vest-wait"><Glyph g="vest" size={40} /><h2>No vest heard from</h2><p className="muted">Switch the vest on near the Wi-Fi it knows.</p><Link className="btn ghost" to="/setup/vest">Set up a vest</Link></div>;
  return <div className="checkgrid">
    <section className="tile" aria-label="Readings arriving"><h2>Readings arriving</h2>
      <div className="rates"><Rate kind="Movement" got={s.imu?.fault || s.imu?.missing ? 0 : s.rates_hz?.imu} want={want.imu} off={s.imu?.missing ? 'not found' : s.imu?.fault ? 'check wires' : undefined} /><Rate kind="Heart" got={s.rates_hz?.ecg} want={want.ecg} />
        <Rate kind="GPS" got={s.gps?.fix ? s.rates_hz?.gps : 0} want={want.gps} off={s.parts?.gnss === false ? 'off' : s.gps?.fix ? undefined : 'no fix'} /></div>
      {s.imu?.missing && <p className="state-bad">The motion board does not answer. Switch the vest off, press its four wires home (3V3, GND, SDA to 4, SCL to 5) and switch it on again.</p>}</section>
    <section className="tile" aria-label="Calibration"><h2>Calibration</h2>
      <div className="cal-rows">
        <div className="cal-row"><Glyph g={s.gyro_calibrated ? 'check' : 'warn'} size={18} /><div><b>Turning</b><span>{s.imu?.missing ? 'needs the motion board' : s.gyro_calibrated ? 'done' : 'lay the vest still for two seconds'}</span></div></div>
        <div className="cal-row"><Glyph g={s.accel_scale_calibrated ? 'check' : 'warn'} size={18} /><div><b>Acceleration</b><span>{s.imu?.missing ? 'needs the motion board' : s.accel_scale_calibrated ? 'done' : 'rest the vest on each of its six sides for two seconds'}</span>
          {!s.accel_scale_calibrated && <div className="poses" aria-label={`${poses} of 6 sides`}>{Array.from({ length: 6 }, (_, k) => <i key={k} className={k < poses ? 'got' : ''} />)}</div>}</div></div>
      </div></section>
    {s.battery && <section className="tile" aria-label="Battery"><h2>Battery</h2><Battery b={s.battery} /></section>}
    <section className="tile" aria-label="Wearer"><h2>Wearer, vest {s.player_id ?? 1}</h2><WearerCard vest={s.player_id ?? 1} w={s.wearer} /></section>
  </div>;
};
