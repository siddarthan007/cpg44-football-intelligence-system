import { useEffect, useRef, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { PitchLines } from '../components/BoardPitch';
import { useGround } from './ground';
import { PitchTrail } from './PitchTrail';
import { sendJson } from './useVest';
import { useVestContext } from './VestPage';

const CORNERS = ['Near left', 'Near right', 'Far right', 'Far left'];
const HOLD_S = 8;
type Spot = { lat: number; lon: number };

/** Walk the four corners with the vest on; each is the average of eight seconds of standing still. */
export const GroundPage = () => {
  const { live, trail } = useVestContext();
  const { ground, reload } = useGround();
  const [size, setSize] = useState<[string, string]>(['105', '68']);
  const [spots, setSpots] = useState<Spot[]>([]);
  const [hold, setHold] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const [again, setAgain] = useState(false);
  const samples = useRef<Spot[]>([]);
  const pos = live?.now.position ?? null, speed = live?.now.speed_kmh ?? 0;
  useEffect(() => { if (ground) setSize([String(ground.length), String(ground.width)]); }, [ground]);
  useEffect(() => {
    if (hold == null || !pos || live?.now.gps_wander) return;
    samples.current.push({ lat: pos.lat, lon: pos.lon });
    // eight seconds, and at least two seconds' worth of positions if the signal came and went
    if (Date.now() - hold < HOLD_S * 1000 || samples.current.length < 8) return;
    const s = samples.current, mid = (k: 'lat' | 'lon') => { const v = s.map(p => p[k]).sort((a, b) => a - b); return v[v.length >> 1]; };
    setHold(null); samples.current = [];
    const next = [...spots, { lat: mid('lat'), lon: mid('lon') }];
    setSpots(next);
    if (next.length === 4) {
      sendJson('PUT', '/api/v1/vest/ground', { corners: next, length: Number(size[0]), width: Number(size[1]) })
        .then(() => { setNote(''); setAgain(false); setSpots([]); return reload(); }).catch((e: Error) => { setNote(e.message); setSpots([]); });
    }
  }, [live]);       // eslint-disable-line react-hooks/exhaustive-deps
  const begin = () => { samples.current = []; setNote(''); setHold(Date.now()); };
  if (ground && !again) return <div className="groundgrid">
    <section className="tile ground-board"><PitchTrail ground={ground} trail={trail} position={pos} view="path" /></section>
    <aside className="tile"><h2>Pitch marked</h2><p className="ground-err"><b>{ground.error_m.toFixed(1)}</b> m<span>typical corner error</span></p>
      <p className="muted">{ground.length} by {ground.width} m. The Live page now has a Pitch view, and the match board shows the vest beside the camera&apos;s players.</p>
      <button className="btn ghost small" onClick={() => setAgain(true)}>Mark again</button></aside>
  </div>;
  const n = spots.length, L = Number(size[0]) || 105, W = Number(size[1]) || 68, at = [[0, W], [L, W], [L, 0], [0, 0]];
  const pct = hold != null ? Math.min(1, (Date.now() - hold) / 1000 / HOLD_S) : 0;
  return <div className="groundgrid">
    <section className="tile ground-board"><svg viewBox={`-8 -8 ${L + 16} ${W + 16}`} className="pitch-trail" aria-hidden="true">
      <rect x={-8} y={-8} width={L + 16} height={W + 16} fill="var(--board-2)" /><rect width={L} height={W} fill="var(--board)" /><PitchLines L={L} W={W} />
      {at.map(([x, y], i) => <g key={i} transform={`translate(${x},${y})`}><circle r={4.4} fill={i < n ? '#1fa971' : i === n ? 'var(--ball)' : 'rgba(255,255,255,.35)'} />
        {i === n && hold != null && <circle r={6} fill="none" stroke="#fff" strokeWidth={1.4} strokeDasharray={`${pct * 37.7} 37.7`} transform="rotate(-90)" />}<text y={1.7} textAnchor="middle" className="corner-n">{i + 1}</text></g>)}
    </svg></section>
    <aside className="tile ground-steps"><h2>Mark the pitch</h2>
      <div className="ground-size">{[0, 1].map(i => <label key={i}>{i ? 'Width' : 'Length'}<input type="number" value={size[i]} disabled={n > 0} onChange={e => setSize(i ? [size[0], e.target.value] : [e.target.value, size[1]])} /><i>m</i></label>)}</div>
      <ol>{CORNERS.map((c, i) => <li key={c} className={i < n ? 'done' : i === n ? 'now' : ''}>{c}{i < n && <Glyph g="check" size={14} />}</li>)}</ol>
      {!pos ? <p className={hold != null ? 'state-warn' : 'muted'}>{hold != null ? 'The signal dropped. Stay on the corner.' : (live?.now.satellites ?? 0) >= 5 ? `The GPS sees ${live!.now.satellites} satellites. Waiting for the position to settle; hold the vest still for a few seconds.` : `Waiting for a GPS fix${live?.now.satellites ? `, ${live.now.satellites} satellites, 5 needed` : ''}. Stand under open sky for a minute.`}</p>
        : <button className="btn" disabled={hold != null || live?.now.gps_wander} onClick={begin}>{hold != null ? `Stand still, ${Math.max(0, Math.ceil(HOLD_S - (Date.now() - hold) / 1000))}` : `Mark ${CORNERS[n].toLowerCase()}`}</button>}
      {hold != null && speed > 1.5 && <p className="state-warn">Moving: stand on the corner.</p>}
      {pos && live?.now.gps_wander ? <p className="state-warn">GPS is not steady here. Move away from walls and trees and wait.</p> : pos && live?.now.gps_weak && <p className="state-warn">Few satellites: wait for more before marking.</p>}
      {n > 0 && hold == null && <button className="link-btn" onClick={() => setSpots(spots.slice(0, -1))}>Mark {CORNERS[n - 1].toLowerCase()} again</button>}
      {note && <p className="state-bad">{note}</p>}
      {again && <button className="link-btn" onClick={() => { setAgain(false); setSpots([]); }}>Keep the old one</button>}
      <p className="muted">Corners as seen from the touchline you stand on.</p></aside>
  </div>;
};
