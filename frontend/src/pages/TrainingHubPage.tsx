import { useEffect, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { api } from '../lib/api';
import type { SystemInfo } from '../lib/types';

type Metrics = { epoch?: number; precision?: number; recall?: number; map50?: number; map50_95?: number };
type Job = { id: string; status: string; epochs: number; progress_pct: number; metrics?: Metrics; error?: string };
type Run = { name: string; metrics: Metrics; best_weights?: string | null; updated_at: number };
type Status = {
  active_job?: Job | null; dataset_path?: string; dataset_ready?: boolean; runs?: Run[];
  strain_model?: { trained?: boolean; validation?: Record<string, number | string> | null };
  outcome_labels?: { collected_samples: number; collected_player_sessions: number; labelled_samples: number; positive_outcomes: number; ready: boolean };
  outcome_window_days?: number;
};


export const TrainingHubPage = () => {
  const [st, setSt] = useState<Status>({});
  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [form, setForm] = useState({ dataset: '', model: 'yolov8m.pt', epochs: 50, batch: 2, imgsz: 1280 });
  const [label, setLabel] = useState({ match: 'live', player: '', outcome: 0, source: '' });
  const [msg, setMsg] = useState<{ ok: boolean; text: string }>();
  const [busy, setBusy] = useState(false);

  const refresh = () => api.trainingStatus().then(b => {
    const s = b as Status; setSt(s); setForm(f => ({ ...f, dataset: f.dataset || s.dataset_path || '' }));
  }).catch(() => undefined);
  useEffect(() => {
    void refresh(); api.systemInfo().then(setInfo).catch(() => setInfo(null));
    const t = window.setInterval(refresh, 3000); return () => window.clearInterval(t);
  }, []);

  const act = async (fn: () => Promise<Record<string, unknown>>, done: string) => {
    setBusy(true); setMsg(undefined);
    try { const r = await fn(); if (r.ok === false) throw new Error(String(r.error ?? 'failed')); setMsg({ ok: true, text: done }); await refresh(); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) }); }
    finally { setBusy(false); }
  };

  const job = st.active_job;
  const running = job && ['running', 'starting', 'stopping'].includes(job.status);
  const inUse = info?.active_config.detector;
  const labels = st.outcome_labels ?? { collected_samples: 0, collected_player_sessions: 0, labelled_samples: 0, positive_outcomes: 0, ready: false };
  const need = 100;

  const runs = (st.runs ?? []).filter(r => (r.metrics.epoch ?? 0) >= 5 && (r.metrics.map50_95 ?? 0) > 0.2).sort((x, y) => (y.metrics.map50_95 ?? 0) - (x.metrics.map50_95 ?? 0));
  return <div className="page">
    <div className="top"><h1>Models</h1>{info?.gpu.available && <span className="muted">{info.gpu.name}</span>}</div>
    {msg && <div className={`notice ${msg.ok ? '' : 'bad'}`}>{msg.text}</div>}

    <section className="tile" aria-label="Player and ball detectors">
      <h2>Player and ball detectors</h2>
      {!runs.length ? <div className="empty">No trained detector yet</div> : <ul className="model-bars">{runs.map(r => <li key={r.name} className={r.name === inUse ? 'on' : ''}>
        <span>{r.name.replaceAll('_', ' ')}{r.name === inUse && <em>in use</em>}</span>
        <i><b style={{ width: `${(r.metrics.map50 ?? 0) * 100}%` }} /><b className="strict" style={{ width: `${(r.metrics.map50_95 ?? 0) * 100}%` }} /></i>
        <strong>{Math.round((r.metrics.map50 ?? 0) * 100)}<small>%</small></strong></li>)}</ul>}
      <p className="model-key"><span><i />found (half overlap)</span><span><i className="strict" />found and tightly boxed</span></p>
      {job && <div className="job"><b>{job.id}</b><div className="rate-bar"><i className="ok" style={{ width: `${job.progress_pct ?? 0}%` }} /></div>
        <span className="num muted">epoch {job.metrics?.epoch ?? 0} of {job.epochs}</span>
        {running && <button className="btn ghost small" onClick={() => void act(() => api.stopTraining(), 'Stopping')}>Stop</button>}</div>}
      <details className="more"><summary>Train a new detector</summary>
        <div className="row-fields">
          <label>Dataset<input style={{ minWidth: 320 }} value={form.dataset} onChange={e => setForm({ ...form, dataset: e.target.value })} disabled={Boolean(running)} /></label>
          <label>Start from<select value={form.model} onChange={e => setForm({ ...form, model: e.target.value })}><option value="yolov8m.pt">YOLOv8 medium</option><option value="yolov8s.pt">YOLOv8 small</option><option value="yolo11m.pt">YOLO11 medium</option></select></label>
          <label>Image size<select value={form.imgsz} onChange={e => setForm({ ...form, imgsz: Number(e.target.value) })}><option value={960}>960</option><option value={1280}>1280</option><option value={1536}>1536</option></select></label>
          <label>Epochs<input type="number" min={1} max={500} value={form.epochs} onChange={e => setForm({ ...form, epochs: Number(e.target.value) })} /></label>
          <button className="btn small" disabled={busy || Boolean(running) || !st.dataset_ready} onClick={() => void act(() => api.startTraining({ data_path: form.dataset, model_name: form.model, epochs: form.epochs, batch: form.batch, imgsz: form.imgsz }), 'Training started')}>Start</button>
        </div></details>
    </section>

    <section className="tile" aria-label="Own injury records">
      <div className="panel-head"><h2>Own injury records</h2>{st.strain_model?.trained && <span className="chip-in-use"><Glyph g="check" size={13} />trained</span>}</div>
      <p className="muted" style={{ margin: '0 0 10px', fontSize: 13.5 }}>The injury indicator starts from published data. With 100 of your own labelled sessions it can be trained on your players.</p>
      <div className="rate" style={{ maxWidth: 560 }}><span>Labelled sessions</span>
        <div className="rate-bar"><i className={labels.ready ? 'ok' : 'warn'} style={{ width: `${Math.min(100, labels.labelled_samples / need * 100)}%` }} /></div>
        <b className="num">{labels.labelled_samples} / {need}</b></div>
      {st.strain_model?.validation && <div className="nums-row">{Object.entries(st.strain_model.validation).slice(0, 4).map(([k, v]) => <div key={k}><b className="num">{String(v)}</b><small>{k.replaceAll('_', ' ')}</small></div>)}</div>}
      <div className="row-fields">
        <button className="btn small" disabled={busy || !labels.ready} onClick={() => void act(() => api.trainStrain(), 'Model trained')}>Train</button>
      </div>
      <details className="more"><summary>Record a session outcome</summary>
        <div className="row-fields">
          <label>Session<input value={label.match} onChange={e => setLabel({ ...label, match: e.target.value })} /></label>
          <label>Vest<input type="number" min={1} value={label.player} onChange={e => setLabel({ ...label, player: e.target.value })} /></label>
          <label>Outcome within {st.outcome_window_days ?? 7} days<select value={label.outcome} onChange={e => setLabel({ ...label, outcome: Number(e.target.value) })}>
            <option value={0}>No time-loss injury</option><option value={1}>Time-loss injury</option></select></label>
          <label>Recorded by<input value={label.source} onChange={e => setLabel({ ...label, source: e.target.value })} placeholder="Physio register, 20 Aug" /></label>
          <button className="btn ghost small" disabled={busy || !label.player || label.source.trim().length < 4}
            onClick={() => void act(() => api.labelPlayerSession({ match_id: label.match, player_id: Number(label.player), injury_label: label.outcome, outcome_window_days: st.outcome_window_days ?? 7, label_source: label.source }), 'Outcome saved')}>Save</button>
        </div></details>
    </section>
  </div>;
};
