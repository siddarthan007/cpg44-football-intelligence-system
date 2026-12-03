import { NavLink, Outlet, useOutletContext } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { useVest } from './useVest';

type Ctx = ReturnType<typeof useVest>;
export const useVestContext = () => useOutletContext<Ctx>();

const signal = (dbm: number) => (dbm >= -60 ? 4 : dbm >= -68 ? 3 : dbm >= -75 ? 2 : 1);

/** Small pictures in place of a status sentence: battery, Wi-Fi, satellites, electrodes. */
function Health({ v }: { v: NonNullable<Ctx['live']> }) {
  const b = v.device.battery, pct = b?.pct, long = (m: number) => (m >= 60 ? `${Math.round(m / 30) / 2} h` : `${Math.max(5, Math.round(m / 5) * 5)} min`), bars = v.device.rssi_dbm != null ? signal(v.device.rssi_dbm) : 0, sats = v.now.satellites ?? 0;
  return <ul className="vhealth" aria-label="Vest health">
    <li title={pct == null ? 'The vest does not report its battery' : b!.charging ? (b!.minutes_to_full ? `Charging, full in about ${long(b!.minutes_to_full)}` : 'Charged') : b!.minutes_left != null ? `About ${long(b!.minutes_left)} left` : undefined}>
      <span className={`batt ${b?.charging ? 'charging' : ''}`}><i style={{ width: `${pct ?? 0}%` }} className={pct != null && pct < 20 && !b?.charging ? 'low' : ''} />{b?.charging && <svg viewBox="0 0 10 14" aria-hidden="true"><path d="M6 0L1 8h3l-1 6 6-9H5z" /></svg>}</span>{pct != null ? `${Math.round(pct)}%` : 'no reading'}{b && !b.charging && b.minutes_left != null ? <small>{long(b.minutes_left)}</small> : null}</li>
    <li title={`Wi-Fi ${v.device.rssi_dbm ?? ''} dBm`}><span className="bars">{[1, 2, 3, 4].map(n => <i key={n} className={n <= bars ? 'on' : ''} style={{ height: 4 + n * 3 }} />)}</span>Wi-Fi</li>
    <li title={`${sats} satellites`} className={v.now.gps_weak || v.now.gps_wander ? 'warn' : v.now.position ? 'ok' : ''}><Glyph g="target" size={15} />{v.now.position ? `±${Math.max(1, Math.round(v.now.position.sigma_m))} m` : `${sats} sat`}</li>
    <li title="Chest electrodes" className={v.device.ecg_lead_off ? 'bad' : v.now.bpm ? 'ok' : ''}><Glyph g="pulse" size={15} />{v.device.ecg_lead_off ? 'pads off' : 'pads on'}</li>
  </ul>;
}

export const VestPage = () => {
  const ctx = useVest();
  const { live } = ctx;
  return <div className="page vest">
    <div className="top">
      <div className="vest-title"><h1>{live?.wearer.name ?? 'Vest'}</h1>
        {live?.wearer.number != null && <span className="shirt">{live.wearer.number}</span>}
        <span className={`onair ${live?.connected ? 'on' : ''}`}><i />{live?.connected ? 'live' : 'offline'}</span></div>
      {live?.connected && <Health v={live} />}
      <nav className="subnav" aria-label="Vest pages">
        <NavLink to="/vest" end>Live</NavLink><NavLink to="/vest/sessions">Sessions</NavLink><NavLink to="/vest/risk">Injury risk</NavLink><NavLink to="/vest/pitch">Mark pitch</NavLink><NavLink to="/vest/check">Vest check</NavLink><NavLink to="/vest/field">Field test</NavLink>
      </nav>
    </div>
    <Outlet context={ctx} />
  </div>;
};
