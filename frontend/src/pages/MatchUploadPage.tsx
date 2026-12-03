import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Glyph } from '../components/Glyph';
import { api, apiUrl } from '../lib/api';

type Job = { match_id: string; status: string; progress_pct?: number | null; current_frame?: number; total_frames?: number; fps?: number | null; error_message?: string | null };
type VestSession = { id: string; start_unix: number | null; duration_s: number | null; active_s: number | null; vests: number[] };
type Calib = { id: string; name: string; pitch?: { length: number; width: number }; camera: string; k1: number; has_thumb: boolean };
const dayOf = (s: number) => new Date(s * 1000).toDateString();
const hm = (s: number) => new Date(s * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

function Ring({ pct }: { pct: number }) {
  const C = 2 * Math.PI * 52;
  return <svg viewBox="0 0 120 120" className="job-ring" role="img" aria-label={`${Math.round(pct)}% done`}><circle cx="60" cy="60" r="52" /><circle cx="60" cy="60" r="52" className="fg" strokeDasharray={`${(pct / 100) * C} ${C}`} transform="rotate(-90 60 60)" /><text x="60" y="71" textAnchor="middle">{Math.round(pct)}</text></svg>;
}

/** Drop a recording on the pitch, say where and who, and start. */
export const MatchUploadPage = () => {
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [name, setName] = useState('');
  const [calibs, setCalibs] = useState<Calib[]>([]);
  const [calib, setCalib] = useState('');
  const [job, setJob] = useState<Job | null>(null);
  const [sessions, setSessions] = useState<VestSession[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : undefined), [file]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);
  useEffect(() => { fetch(apiUrl('/api/v1/vest-sessions')).then(r => (r.ok ? r.json() : [])).then(setSessions).catch(() => setSessions([])); }, []);
  useEffect(() => { fetch(apiUrl('/api/v1/calibrations')).then(r => r.json()).then((rows: Calib[]) => { setCalibs(rows); if (rows[0]) setCalib(rows[0].id); }).catch(() => setCalibs([])); }, []);
  useEffect(() => {
    if (!job || ['completed', 'failed'].includes(job.status)) return;
    const timer = window.setInterval(() => api.progress(job.match_id).then(b => setJob(b as unknown as Job)).catch(() => undefined), 1500);
    return () => window.clearInterval(timer);
  }, [job?.match_id, job?.status]);
  const take = (f?: File | null) => { if (!f) return; setFile(f); setJob(null); setError(null); setName(n => n || f.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ')); };
  const upload = async () => {
    if (!file) return;
    setBusy(true); setError(null); setJob(null);
    const form = new FormData();
    form.append('file', file); form.append('match_name', name.trim() || 'Match');
    if (calib) form.append('calibration_id', calib);
    if (picked.length) form.append('vest_sessions', picked.join(','));
    try { const r = await api.uploadMatch(form); setJob({ match_id: r.match_id, status: r.status, progress_pct: 0 }); }
    catch (e) { setError(e instanceof Error ? e.message : 'Upload failed'); } finally { setBusy(false); }
  };
  const running = Boolean(job && !['completed', 'failed'].includes(job.status));
  // the recording's own date decides which vest sessions are worth offering
  const when = file ? file.lastModified / 1000 : null;
  const same = sessions.filter(v => v.start_unix && when && dayOf(v.start_unix) === dayOf(when) && (v.active_s ?? 0) >= 60);

  return <div className="page add-page">
    <div className="add-stage">
      <label className={`add-drop ${over ? 'over' : ''} ${file ? 'has' : ''}`} onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={e => { e.preventDefault(); setOver(false); take([...e.dataTransfer.files].find(f => f.type.startsWith('video/') || /\.(mp4|mov|mkv|webm)$/i.test(f.name))); }}>
        <input type="file" accept="video/mp4,video/quicktime,video/x-matroska,video/webm" onChange={e => take(e.target.files?.[0])} disabled={running || busy} />
        {preview ? <video src={preview} muted autoPlay loop playsInline /> : <>
          <svg className="add-pitch" viewBox="0 0 105 68" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><path d="M0 0H105V68H0ZM52.5 0V68M0 13.8H16.5V54.2H0M105 13.8H88.5V54.2H105M0 24.8H5.5V43.2H0M105 24.8H99.5V43.2H105" /><circle cx="52.5" cy="34" r="9.15" /></svg>
          <span className="add-call"><b>Add a match</b><span>Drop the recording here, or press to choose it</span></span></>}
        {job && <span className="add-job">{job.status === 'completed' ? <Link className="btn light" to={`/review/${encodeURIComponent(job.match_id)}`}>Open the match</Link>
          : job.status === 'failed' ? <b>It did not finish</b> : <><Ring pct={job.progress_pct ?? 0} /><span>{job.total_frames ? `${job.current_frame ?? 0} of ${job.total_frames} frames` : 'getting ready'}</span></>}</span>}
      </label>
    </div>
    {(error || job?.error_message) && <p className="notice bad">{error ?? job?.error_message}</p>}
    <div className="add-ticket">
      <label className="tk-name"><span>Match</span><input value={name} onChange={e => setName(e.target.value)} placeholder="Name it" /></label>
      <div className="tk-ground"><span>Ground</span><div>
        {calibs.map(c => <button key={c.id} aria-pressed={calib === c.id} onClick={() => setCalib(calib === c.id ? '' : c.id)} title={c.name}>
          {c.has_thumb ? <img src={apiUrl(`/api/v1/calibrations/${c.id}/thumb`)} alt={c.name} /> : <Glyph g="pitch" size={26} />}</button>)}
        <Link to="/setup/pitch" className="tk-new" aria-label="New ground">+</Link></div>
        <small>{calibs.find(c => c.id === calib)?.name ?? 'No ground: no distances'}</small></div>
      <div className="tk-vests"><span>Vests that day</span>
        {same.length ? <div>{same.slice(0, 4).map(v => <button key={v.id} aria-pressed={picked.includes(v.id)} onClick={() => setPicked(p => (p.includes(v.id) ? p.filter(x => x !== v.id) : [...p, v.id]))}>
          <Glyph g="vest" size={15} />{v.vests.length ? `Vest ${v.vests.join(', ')}` : 'Vest'}, {hm(v.start_unix!)}</button>)}</div>
          : <small>{file ? 'none recorded on the day of this video' : 'shown once a video is chosen'}</small>}</div>
      <button className="btn go-big" disabled={!file || busy || running} onClick={() => void upload()}>{busy ? 'Uploading' : running ? 'Working' : 'Analyse'}</button>
    </div>
  </div>;
};
