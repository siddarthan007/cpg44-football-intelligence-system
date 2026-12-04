import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Glyph, type GlyphName } from '../components/Glyph';
import { LiveBoard } from '../components/LiveBoard';
import { api, apiUrl } from '../lib/api';
import { clock, TEAM_HEX } from '../lib/analysis';
import { BallChip } from '../components/BallSpeed';
import { Joined } from '../components/Joined';
import { Dial } from '../vest/Dials';
import { ZONES } from '../lib/physical';
import type { Insight } from '../lib/analysis';
import { useLive } from '../lib/useLive';
import { toPitch, useGround } from '../vest/ground';
import type { VestLive } from '../vest/types';
import { getJson } from '../vest/useVest';
import type { LivePlayer } from '../lib/types';

type Camera = { id: string; name: string; type: string };
type Calib = { id: string; name: string; has_thumb?: boolean };
type Vision = { running?: boolean; status?: string; camera_id?: string | null; error?: string | null };
type Vest = { connected?: boolean; clock_synced?: boolean; battery?: { pct?: number } | null };
const KIND_GLYPH: Record<Insight['kind'], GlyphName> = { tactical: 'tactics', physical: 'run', fused: 'pulse', data: 'eye' };

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const label = (p: LivePlayer) => p.name || (p.jersey != null ? `#${p.jersey}` : `Player ${p.track_id}`);
const kmh = (v: number | null | undefined) => (v == null ? undefined : v * 3.6);
const zoneOf = (v: number) => ZONES.find(z => v >= z.from && v < z.to) ?? ZONES[0];
const fmt = (v: number | undefined, digits = 0) => (v == null ? 'n/a' : v.toFixed(digits));

/** Start panel shown while nothing is being tracked: everything needed to go live on one card. */
function StartPanel({ vision, onStarted }: { vision: Vision; onStarted: () => void }) {
  const [cams, setCams] = useState<Camera[]>();
  const [calibs, setCalibs] = useState<Calib[]>();
  const [vest, setVest] = useState<Vest>();
  const [cam, setCam] = useState('');
  const [calib, setCalib] = useState('');
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState<string>();
  const [error, setError] = useState<string>();
  const fileInput = useRef<HTMLInputElement>(null);
  const loadCams = useCallback(() => api.cameras().then(rows => { const c = rows as unknown as Camera[]; setCams(c); if (c[0]) setCam(v => v || c[0].id); }).catch(() => setCams([])), []);
  useEffect(() => {
    void loadCams();
    fetch(apiUrl('/api/v1/calibrations')).then(r => r.json()).then((rows: Calib[]) => { setCalibs(rows); if (rows[0]) setCalib(v => v || rows[0].id); }).catch(() => setCalibs([]));
    api.wearableStatus().then(v => setVest(v as Vest)).catch(() => setVest({ connected: false }));
  }, []);
  const start = async () => {
    setBusy(true); setError(undefined);
    try { await api.startCamera(cam, calib ? { calibration_id: calib } : undefined); onStarted(); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  // a recorded match goes through the same live pipeline as a camera, and loops at the end
  const addVideo = async (file: File) => {
    setUploading(file.name); setError(undefined);
    try {
      const form = new FormData(); form.append('file', file);
      const added = await api.uploadCameraVideo(form);
      await loadCams(); setCam(added.id);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setUploading(undefined); if (fileInput.current) fileInput.current.value = ''; }
  };
  const videoButton = <>
    <input ref={fileInput} type="file" accept="video/mp4,video/quicktime,video/x-matroska,video/webm,.mp4,.mov,.mkv,.avi,.webm" hidden
      onChange={e => { const f = e.target.files?.[0]; if (f) void addVideo(f); }} />
    <button className="btn ghost" disabled={!!uploading} onClick={() => fileInput.current?.click()}>
      <Glyph g="upload" size={15} />{uploading ? `Adding ${uploading}` : 'Use a recorded video'}</button>
  </>;
  const starting = vision.running && vision.status !== 'running';
  const rows: { g: GlyphName; title: string; state: 'done' | 'todo' | 'warn'; text: string; to: string; action: string }[] = [
    { g: 'camera', title: 'Camera', to: '/setup/cameras', action: cams?.length ? 'Manage' : 'Connect',
      state: cams?.length ? 'done' : 'todo', text: cams == null ? 'checking' : cams.length ? `${cams.length} ready` : 'none connected' },
    { g: 'pitch', title: 'Ground', to: '/setup/pitch', action: calibs?.length ? 'Edit' : 'Calibrate',
      state: calibs?.length ? 'done' : 'warn', text: calibs == null ? 'checking' : calibs.length ? `${calibs.length} saved` : 'no metres without it' },
    { g: 'vest', title: 'Vests', to: '/vest', action: 'Open',
      state: vest?.connected ? 'done' : 'warn', text: vest == null ? 'checking' : vest.connected ? (vest.clock_synced ? 'streaming' : 'syncing clock') : 'video only' },
  ];
  return <section className="panel live-start" aria-label="Start live tracking">
    <div className="live-start-copy">
      <h2>{starting ? 'Starting the camera' : 'Not tracking'}</h2>
      <p className="muted">{starting ? 'The first processed frame appears in a few seconds.' : 'Pick a camera, or a recorded video, and the ground it films.'}</p>
      {cams && cams.length > 0 && !starting && <div className="live-start-form">
        <label><span>Camera</span><select value={cam} onChange={e => setCam(e.target.value)}>{cams.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label><span>Ground</span><select value={calib} onChange={e => setCalib(e.target.value)}>
          <option value="">Not calibrated</option>{calibs?.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <button className="btn" disabled={busy || !cam || !!uploading} onClick={() => void start()}><Glyph g="play" size={15} />Start</button>
      </div>}
      {!starting && <div className="live-start-alt">
        {cams && !cams.length && <Link className="btn" to="/setup/cameras"><Glyph g="sources" size={15} />Connect a camera</Link>}
        {videoButton}
      </div>}
      {starting && <progress className="spinner" aria-label="Starting the camera" />}
      {(error || vision.error) && <p className="notice bad">{error || vision.error}</p>}
    </div>
    <ul className="live-checks">
      {rows.map(r => <li key={r.title} className={r.state}>
        <span className="ico"><Glyph g={r.g} size={18} /></span>
        <div><strong>{r.title}</strong><small>{r.text}</small></div>
        <Link className="btn ghost small" to={r.to}>{r.action}</Link>
      </li>)}
    </ul>
  </section>;
}

function PlayerPanel({ p, team }: { p: LivePlayer; team: string }) {
  const w = p.wearable_metrics ?? {};
  const hr = num(w.hr), trimp = num(p.load?.trimp);
  const r = p.readiness;
  const zones = ZONES.map(z => ({ from: z.from, colour: z.colour }));
  return <aside className="panel live-player" aria-label="Selected player">
    <div className="panel-head"><h2><i className="dot" style={{ background: TEAM_HEX[p.team] ?? TEAM_HEX[0], marginRight: 8 }} />{label(p)}</h2>
      <span className="muted">{team}{p.wearable ? ', vest' : ''}</span></div>
    <div className="lp-dials"><Dial value={kmh(p.speed_mps) ?? null} max={36} zones={zones} mark={kmh(p.top_speed_mps)} label="Speed" unit="km/h" digits={0} sub={p.top_speed_mps ? `top ${kmh(p.top_speed_mps)!.toFixed(1)}` : undefined} />
      {p.wearable ? <Dial value={hr ?? null} min={40} max={200} label="Heart rate" unit="bpm" sub={trimp != null ? `load ${fmt(trimp)}` : undefined} />
        : <Dial value={num(p.load?.metabolic_power_wkg) ?? null} max={60} zones={[0, 10, 20, 35, 50].map((from, i) => ({ from, colour: ZONES[i].colour }))} label="Power" unit="W/kg" />}</div>
    <ul className="lp-facts"><li><b>{fmt(num(p.distance_m))}</b>metres</li><li><b>{fmt(num(p.load?.hsr_m))}</b>m fast</li><li><b>{p.load?.sprints ?? 0}</b>sprints</li></ul>
    {r && r.status !== 'signal_limited' && <div className={`cue ${r.status}`}><strong>{r.action}</strong><span>{r.reason}</span></div>}
  </aside>;
}

export const LivePage = () => {
  const { data, connected } = useLive('live');
  const [vision, setVision] = useState<Vision>({});
  const [view, setView] = useState<'positions' | 'heat'>('positions');
  const [selected, setSelected] = useState<number>();
  const [frameOk, setFrameOk] = useState(false);
  const [busy, setBusy] = useState(false);
  // with the pitch marked by GPS, the vest's own position stands beside the camera's players
  const { ground } = useGround();
  const [vestLive, setVestLive] = useState<VestLive>();
  useEffect(() => {
    const pull = () => getJson<VestLive>('/api/v1/vest/live?since=1e12').then(setVestLive).catch(() => setVestLive(undefined));
    void pull(); const t = window.setInterval(() => void pull(), 500); return () => window.clearInterval(t);
  }, []);
  const boardPanel = useRef<HTMLElement>(null);
  const pollVision = useCallback(() => api.visionStatus().then(v => setVision(v as Vision)).catch(() => setVision({})), []);
  useEffect(() => { void pollVision(); const t = window.setInterval(() => void pollVision(), 2000); return () => window.clearInterval(t); }, [pollVision]);

  const live = data?.provenance.live === true;
  const players = useMemo(() => [...(data?.players ?? [])].sort((a, b) => (a.team || 9) - (b.team || 9) || (Number(a.jersey ?? 999) - Number(b.jersey ?? 999)) || a.track_id - b.track_id), [data]);
  const player = players.find(p => p.track_id === selected);
  const m = data?.match;
  const L = m?.pitch_length_m ?? 105, W = m?.pitch_width_m ?? 68;
  const kind = (m as { pitch_kind?: 'football' | 'futsal' } | undefined)?.pitch_kind;
  const teamName = (k: number) => (k === 1 ? m?.home_team : k === 2 ? m?.away_team : undefined) || (k ? `Team ${k}` : 'Unassigned');
  const p1 = num(data?.possession_pct?.['1']), p2 = num(data?.possession_pct?.['2']);
  const hasControl = p1 != null && p2 != null && p1 + p2 > 0;
  const metric = data?.metric === true;
  const elapsed = (data?.frame_index ?? 0) / (data?.source_fps || 25);
  const insights = (data?.coach_insights ?? []).filter(c => c.kind !== 'data');
  const warnings = [...(data?.data_quality?.warnings ?? []), ...(data?.coach_insights ?? []).filter(c => c.kind === 'data').map(c => c.title)];
  const vests = players.filter(p => p.wearable).length;
  const gps = vestLive?.connected ? vestLive.now.position : null;
  const spot = ground && gps ? toPitch(ground, gps.lat, gps.lon) : null;
  const vestMark = spot ? { x: (spot[0] / ground!.length) * L, y: (spot[1] / ground!.width) * W, bpm: vestLive!.now.bpm } : null;
  const stop = async () => { setBusy(true); try { await api.stopVision(); await pollVision(); } finally { setBusy(false); } };
  const full = () => { if (document.fullscreenElement) void document.exitFullscreen(); else void boardPanel.current?.requestFullscreen?.(); };

  if (!live) return <div className="page live">
    <div className="top"><h1>Live</h1>
      {vision.running && <button className="btn ghost small" disabled={busy} onClick={() => void stop()}><Glyph g="pause" size={14} />Stop</button>}</div>
    <StartPanel vision={vision} onStarted={() => void pollVision()} />
  </div>;

  // the fastest players first; everyone tracked stays in the list
  const byPace = [...players].sort((a, b) => (b.speed_mps ?? -1) - (a.speed_mps ?? -1));
  const anyVest = players.some(p => p.wearable);

  return <div className="page live">
    <div className="top">
      <div className="live-title"><h1>Live</h1><span className={`live-pill ${connected ? 'on' : ''}`}><i />{connected ? 'on air' : 'reconnecting'}</span>
        <time className="num" aria-label="Elapsed">{clock(elapsed)}</time></div>
      <div className="health" aria-label="Feed quality">
        <span title="Frames processed per second" className={(data?.processing_fps ?? 0) >= 10 ? 'state-ok' : 'state-warn'}><Glyph g="camera" size={16} />{fmt(data?.processing_fps, 0)} fps</span>
        <span title={metric ? 'Pitch calibrated' : 'Pitch not calibrated: no metres'} className={metric ? 'state-ok' : 'state-warn'}><Glyph g="pitch" size={16} />{metric ? 'calibrated' : 'not calibrated'}</span>
        <span title="Players wearing a linked vest"><Glyph g="vest" size={16} />{vests}</span>
        <button className="btn ghost small" disabled={busy} onClick={() => void stop()}><Glyph g="pause" size={14} />Stop</button>
      </div>
    </div>

    <div className="scoreline" aria-label="Ball control">
      <span className="side"><i className="dot a" />{teamName(1)}</span>
      {hasControl ? <><span className="ctrl-bar" aria-hidden="true"><i style={{ width: `${p1}%` }} /><i style={{ width: `${p2}%` }} /></span>
        <span className="ctrl-val">{Math.round(p1!)} : {Math.round(p2!)}</span></> : <span className="muted">control builds as play runs</span>}
      <span className="side">{teamName(2)}<i className="dot b" /></span>
    </div>

    <div className="stage">
      <section className="panel" aria-label="Camera" style={{ padding: 10 }}>
        <div className="film">
          <img src={apiUrl('/api/v1/live/mjpeg')} alt="Processed camera view" onLoad={() => setFrameOk(true)} onError={() => setFrameOk(false)}
            style={{ width: '100%', height: '100%', objectFit: 'contain', display: frameOk ? 'block' : 'none' }} />
          {!frameOk && <progress className="spinner light" aria-label="Waiting for the camera" />}
          {metric && frameOk && <BallChip kmh={data?.ball?.speed_kmh} />}
        </div>
      </section>
      <section className="panel board-panel" aria-label="Pitch" style={{ padding: 10 }} ref={boardPanel}>
        <div className="panel-head" style={{ marginBottom: 8 }}>
          <div className="seg" role="group" aria-label="Pitch view">
            <button aria-pressed={view === 'positions'} onClick={() => setView('positions')}><Glyph g="moment" size={15} />Positions</button>
            <button aria-pressed={view === 'heat'} disabled={!data?.heatmap} onClick={() => setView('heat')}><Glyph g="heat" size={15} />Heat</button>
          </div>
          <button className="icon-btn" onClick={full} aria-label="Full screen" title="Full screen"><Glyph g="expand" size={16} /></button>
        </div>
        {metric ? <div className="board-wrap"><LiveBoard L={L} W={W} kind={kind} players={players} ball={data?.ball ?? null} heat={data?.heatmap} vest={vestMark}
          mode={view} selected={player?.track_id} onSelect={setSelected} /></div>
          : <div className="empty"><Glyph g="pitch" size={36} /><span>Calibrate the ground to place players</span><Link className="btn ghost small" to="/setup/pitch">Pitch setup</Link></div>}
      </section>
    </div>

    {warnings.length > 0 && <details className="feed-notes">
      <summary><Glyph g="info" size={14} /><span>{warnings[0]}</span>{warnings.length > 1 && <b>{warnings.length - 1} more</b>}</summary>
      <ul>{warnings.slice(1).map(w => <li key={w}>{w}</li>)}</ul>
    </details>}


    {insights.length > 0 && <section className="panel" aria-label="Worth acting on">
      <div className="panel-head"><h2>Worth acting on</h2></div>
      {insights.map(c => <div key={c.id} className={`finding ${c.kind}`}>
        <span className="kind"><Glyph g={KIND_GLYPH[c.kind] ?? 'tactics'} size={16} /></span>
        <div><h3>{c.title}{c.team ? <i className="dot" style={{ background: TEAM_HEX[c.team], marginLeft: 8 }} /> : null}</h3>
          <p>{c.finding}</p><p className="act"><Glyph g="fwd" size={14} />{c.action}</p></div>
        <span />
      </div>)}
    </section>}

    {vestLive?.connected && <Joined vest={vestLive} player={players.find(p => p.wearable)} onPick={setSelected} colour={TEAM_HEX} />}

    <div className="lower">
      <section className="panel" aria-label="Players">
        <div className="panel-head"><h2>Players</h2><span className="muted num">{players.length} in view</span></div>
        {!players.length ? <div className="empty"><Glyph g="squad" size={30} />Waiting for players</div>
          : <div className="table-scroll"><table className="squad-table live-squad">
            <thead><tr><th>Player</th><th className="num now-col">Speed now</th><th className="num">Distance</th><th className="num" title="Metres above 19.8 km/h">High speed</th>
              <th className="num" title="Efforts above 25.2 km/h">Sprints</th><th className="num" title="Speed changes faster than 2 m/s²">Acc / Dec</th><th className="num">Top</th>{anyVest && <th className="num">bpm</th>}</tr></thead>
            <tbody>{byPace.map(p => { const now = kmh(p.speed_mps); const z = now != null ? zoneOf(now) : null; const ld = p.load ?? {};
              return <tr key={p.track_id} aria-selected={player?.track_id === p.track_id} onClick={() => setSelected(p.track_id)}
              tabIndex={0} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(p.track_id); } }}>
              <td><i className="dot" style={{ background: TEAM_HEX[p.team] ?? TEAM_HEX[0] }} />{label(p)}{p.wearable && <Glyph g="vest" size={13} />}</td>
              <td className="num now-col">{now != null && z ? <span className="now"><span className="now-bar" aria-hidden="true"><i style={{ width: `${Math.min(1, now / 32) * 100}%`, background: z.colour }} /></span>{now.toFixed(0)}</span> : ''}</td>
              <td className="num">{p.distance_m != null ? `${p.distance_m.toFixed(0)} m` : ''}</td>
              <td className="num">{ld.hsr_m != null ? Math.round(ld.hsr_m) : ''}</td>
              <td className="num">{ld.sprints ? ld.sprints : ''}</td>
              <td className="num">{ld.accel_efforts != null || ld.decel_efforts != null ? `${ld.accel_efforts ?? 0} / ${ld.decel_efforts ?? 0}` : ''}</td>
              <td className="num">{p.top_speed_mps ? (p.top_speed_mps * 3.6).toFixed(1) : ''}</td>
              {anyVest && <td className="num">{p.wearable ? fmt(num(p.wearable_metrics?.hr)) : ''}</td>}
            </tr>; })}</tbody>
          </table></div>}
      </section>
      {player ? <PlayerPanel p={player} team={teamName(player.team)} /> : <aside className="panel"><div className="empty"><Glyph g="run" size={28} />Pick a player for speed, distance and load</div></aside>}
    </div>

  </div>;
};
