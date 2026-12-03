import { Link } from 'react-router-dom';
import { Glyph } from './Glyph';
import { Dial } from '../vest/Dials';
import { EFFORT, HEART_FROM, SPEED_FROM, loadZone } from '../vest/effort';
import type { VestLive } from '../vest/types';
import type { LivePlayer } from '../lib/types';
import { joinSpeed } from '../lib/joined';

const at = (v: number) => `${Math.min(100, (v / 36) * 100)}%`;

/** One player, both views: what the camera sees and what the vest feels, side by side. */
export function Joined({ vest, player, onPick, colour }: { vest: VestLive; player?: LivePlayer; onPick: (id: number) => void; colour: Record<number, string> }) {
  const n = vest.now, T = vest.totals, max = vest.heart_zones.hr_max;
  const cam = player?.speed_mps != null && player.position_status === 'observed' ? player.speed_mps * 3.6 : null;
  const j = joinSpeed(cam, player?.speed_error_mps ?? null, n.speed_kmh, n.hdop, n.satellites);
  const who = vest.wearer.name ?? `Vest ${vest.player_id ?? 1}`;
  return <section className="joined" aria-label="Camera and vest together">
    <header>
      <span className="joined-who">{player && <i className="dot" style={{ background: colour[player.team] ?? colour[0] }} />}<b>{who}</b></span>
      <span className={`joined-link ${player ? 'on' : ''}`}><Glyph g="camera" size={15} /><i /><Glyph g="vest" size={15} /></span>
      {player ? <button className="btn ghost small" onClick={() => onPick(player.track_id)}>Show on the list</button>
        : <small className="muted">Finding this player by movement. Keep the wearer in view and moving.</small>}
    </header>
    <div className="joined-body">
      <div className="joined-speed">
        <p><b>{j ? j.kmh.toFixed(1) : '--'}</b>km/h{j && <em>± {j.error.toFixed(1)}</em>}</p>
        <div className="joined-rail" role="img" aria-label={j ? `Speed ${j.kmh.toFixed(1)} km/h` : 'No speed yet'}>
          {SPEED_FROM.map((f, i) => <i key={f} style={{ left: at(f), width: `${((Math.min(36, SPEED_FROM[i + 1] ?? 36) - f) / 36) * 100}%`, background: EFFORT[i] }} />)}
          {j?.camera != null && <span className="pin cam" style={{ left: at(j.camera) }} title={`Camera ${j.camera.toFixed(1)} km/h`}><Glyph g="camera" size={12} /></span>}
          {j?.gps != null && <span className="pin gps" style={{ left: at(j.gps) }} title={`GPS ${j.gps.toFixed(1)} km/h`}><Glyph g="vest" size={12} /></span>}
          {j && <span className="joined-mark" style={{ left: at(j.kmh) }} />}
        </div>
        <ul><li><Glyph g="camera" size={14} />{j?.camera != null ? `${j.camera.toFixed(1)} km/h` : 'not in view'}</li>
          <li><Glyph g="vest" size={14} />{j?.gps != null ? `${j.gps.toFixed(1)} km/h` : (n.satellites ?? 0) < 5 ? `${n.satellites ?? 0} satellites` : 'no speed'}</li></ul>
      </div>
      <Dial value={n.bpm} min={40} max={max ?? 200} zones={max ? [{ from: 40, colour: 'var(--line-2)' }, ...HEART_FROM.map((f, i) => ({ from: f * max, colour: EFFORT[i] }))] : undefined}
        label="Heart rate" unit="bpm" sub={n.bpm == null ? 'waiting for a beat' : max ? `${Math.round((n.bpm / max) * 100)}% of maximum` : undefined} />
      <Dial value={n.load_rate} max={18} zones={[0, 3, 6, 9, 13].map((from, i) => ({ from, colour: EFFORT[i] }))} label="Intensity" unit="load a minute" digits={1}
        sub={n.imu_fault ? 'check the motion sensor' : n.load_rate == null ? 'starting' : ['resting', 'easy', 'steady', 'hard', 'very hard'][loadZone(n.load_rate)]} />
      <dl className="joined-facts">
        <div><dt>Body load</dt><dd>{T.body_load.toFixed(T.body_load < 100 ? 1 : 0)}</dd></div>
        <div><dt>Distance</dt><dd>{player?.distance_m != null ? Math.round(player.distance_m) : T.distance_m != null ? Math.round(T.distance_m) : '--'}<small>m</small></dd></div>
        <div><dt>Sprints</dt><dd>{player?.load?.sprints ?? T.sprints ?? '--'}</dd></div>
        <div><dt>Hard stops</dt><dd>{T.dec_bands?.[2] ?? '--'}</dd></div>
        <div><dt>Impacts</dt><dd>{T.impacts.reduce((a, b) => a + b, 0)}</dd></div>
      </dl>
      <Link className="joined-more" to="/vest">Vest page</Link>
    </div>
  </section>;
}
