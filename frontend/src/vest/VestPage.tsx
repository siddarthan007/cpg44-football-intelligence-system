import { NavLink, Outlet, useOutletContext } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { useVest } from './useVest';

type Ctx = ReturnType<typeof useVest>;
export const useVestContext = () => useOutletContext<Ctx>();

const signal = (dbm: number) => (dbm >= -60 ? 4 : dbm >= -68 ? 3 : dbm >= -75 ? 2 : 1);

/** Small pictures in place of a status sentence: battery, Wi-Fi, satellites, electrodes. */
function Health({ v }: { v: NonNullable<Ctx['live']> }) {
  const pct = v.device.battery?.pct, bars = v.device.rssi_dbm != null ? signal(v.device.rssi_dbm) : 0, sats = v.now.satellites ?? 0;
  return <ul className="vhealth" aria-label="Vest health">
    <li title={pct != null ? `Battery ${Math.round(pct)}%` : 'On USB power'}>
      <span className="batt"><i style={{ width: `${pct ?? 100}%` }} className={pct != null && pct < 20 ? 'low' : ''} /></span>{pct != null ? `${Math.round(pct)}%` : 'USB'}</li>
    <li title={`Wi-Fi ${v.device.rssi_dbm ?? ''} dBm`}><span className="bars">{[1, 2, 3, 4].map(n => <i key={n} className={n <= bars ? 'on' : ''} style={{ height: 4 + n * 3 }} />)}</span>Wi-Fi</li>
    <li title={`${sats} satellites`} className={v.now.position ? 'ok' : ''}><Glyph g="target" size={15} />{v.now.position ? `±${Math.max(1, Math.round(v.now.position.sigma_m))} m` : `${sats} sat`}</li>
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
        <NavLink to="/vest" end>Live</NavLink><NavLink to="/vest/sessions">Sessions</NavLink><NavLink to="/vest/risk">Injury risk</NavLink><NavLink to="/vest/check">Vest check</NavLink>
      </nav>
    </div>
    <Outlet context={ctx} />
  </div>;
};
