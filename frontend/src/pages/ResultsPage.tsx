import { useEffect, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { apiUrl } from '../lib/api';

type J = Record<string, any>;
interface Row { label: string; before: number; after: number; unit?: string; note?: string }

/** Two-series horizontal bars on one 0..100 scale: before in grey, now in ink. HTML, so text stays readable. */
function BeforeAfter({ rows }: { rows: Row[] }) {
  return <figure className="ev-chart" style={{ margin: 0 }}>
    <div className="ev-legend"><span><i style={{ background: '#b9c4bf' }} />before</span><span><i style={{ background: 'var(--ink)' }} />now</span></div>
    <div className="ba">
      {rows.map(r => <div key={r.label} className="ba-row" title={`${r.label}: ${r.before.toFixed(1)} to ${r.after.toFixed(1)} (${r.note})`}>
        <span className="ba-label">{r.label}</span>
        <span className="ba-bars">
          <i className="before" style={{ width: `${r.before}%` }} />
          <i className="after" style={{ width: `${r.after}%` }} />
        </span>
        <span className="ba-val num"><small>{r.before.toFixed(0)}</small>{r.after.toFixed(1)}</span>
      </div>)}
      <div className="ba-row ba-axis"><span /><span className="ba-ticks">{[0, 25, 50, 75, 100].map(v => <em key={v} style={{ left: `${v}%` }}>{v}</em>)}</span><span /></div>
    </div>
    <details className="ev-table"><summary>Table</summary><table><thead><tr><th>Measure</th><th className="num">Before</th><th className="num">Now</th><th>Data</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.label}><td>{r.label}</td><td className="num">{r.before.toFixed(1)}</td><td className="num">{r.after.toFixed(1)}</td><td>{r.note}</td></tr>)}</tbody></table></details>
  </figure>;
}

type Model = { auc: number; roc: [number, number][]; brier: number; average_precision: number };
const LINE = ['#0f5c46', '#e2582d', '#8a9a92', '#c9a227'];

/** How well each model ranks a risky week above a safe one: further above the diagonal is better. */
function Roc({ models }: { models: Record<string, Model> }) {
  const S = 250, P = 30, x = (v: number) => P + v * (S - P - 8), y = (v: number) => S - P - v * (S - P - 8), rows = Object.entries(models).sort((a, b) => b[1].auc - a[1].auc);
  return <figure className="roc"><svg viewBox={`0 0 ${S} ${S}`} role="img" aria-label={rows.map(([n, m]) => `${n} ${m.auc}`).join(', ')}>
    {[0, 0.5, 1].map(v => <g key={v}><line x1={x(v)} x2={x(v)} y1={y(0)} y2={y(1)} className="gl" /><line x1={x(0)} x2={x(1)} y1={y(v)} y2={y(v)} className="gl" /><text x={x(v)} y={S - 14} textAnchor="middle">{v}</text><text x={P - 6} y={y(v) + 4} textAnchor="end">{v}</text></g>)}
    <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} className="chance" />
    {rows.map(([n, m], i) => <path key={n} d={m.roc.map((p, k) => `${k ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('')} fill="none" stroke={LINE[i]} strokeWidth={i ? 1.6 : 3} />)}</svg>
    <ul>{rows.map(([n, m], i) => <li key={n}><i style={{ background: LINE[i] }} />{n}<b>{m.auc.toFixed(3)}</b></li>)}</ul></figure>;
}

function Calibration({ rows }: { rows: { predicted: number; observed: number; n: number }[] }) {
  const S = 250, P = 34, top = Math.max(...rows.flatMap(r => [r.predicted, r.observed])) * 1.1, x = (v: number) => P + (v / top) * (S - P - 8), y = (v: number) => S - P - (v / top) * (S - P - 8);
  return <svg viewBox={`0 0 ${S} ${S}`} className="roc-cal" role="img" aria-label="Predicted against observed share"><line x1={x(0)} y1={y(0)} x2={x(top)} y2={y(top)} className="chance" />
    {[0, top / 2, top].map(v => <g key={v}><text x={x(v)} y={S - 14} textAnchor="middle">{(v * 100).toFixed(1)}%</text><text x={P - 5} y={y(v) + 4} textAnchor="end">{(v * 100).toFixed(1)}</text></g>)}
    <path d={rows.map((r, i) => `${i ? 'L' : 'M'}${x(r.predicted)},${y(r.observed)}`).join('')} fill="none" stroke="#0f5c46" strokeWidth={2} />
    {rows.map((r, i) => <circle key={i} cx={x(r.predicted)} cy={y(r.observed)} r={4.5} fill="#0f5c46"><title>{`predicted ${(r.predicted * 100).toFixed(2)}%, seen ${(r.observed * 100).toFixed(2)}%`}</title></circle>)}</svg>;
}

function Tile({ g, value, label }: { g: Parameters<typeof Glyph>[0]['g']; value: string; label: string }) {
  return <div className="panel" style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
    <span className="muted"><Glyph g={g} size={22} /></span>
    <div><div className="num" style={{ fontSize: value.length > 9 ? 17 : 22, fontWeight: 700, whiteSpace: 'nowrap' }}>{value}</div><div className="muted" style={{ fontSize: 12.5 }}>{label}</div></div>
  </div>;
}

export const ResultsPage = () => {
  const [e, setE] = useState<J>();
  const [err, setErr] = useState<string>();
  useEffect(() => { fetch(apiUrl('/api/v1/evidence')).then(r => r.json()).then(setE).catch(x => setErr(String(x))); }, []);
  if (err) return <div className="page"><p className="notice bad">{err}</p></div>;
  if (!e) return <div className="page"><p className="loading-line">Reading results</p></div>;

  const trk = (e[Object.keys(e).find(k => k.startsWith('tracking_test')) ?? ''] ?? {}) as J;
  const tr = trk.tracking ?? {};
  const old = tr['bytetrack (production)'], now = tr['imm-eiou+cmc+reid +link'];
  const det = e.detector_test_soccernet ?? {}, cmp = e.detector_compare ?? {};
  const bestDet = Object.entries(cmp).sort((a: any, b: any) => (b[1].map50_95 ?? 0) - (a[1].map50_95 ?? 0))[0]?.[1] as J | undefined;
  const nowDet = bestDet && bestDet.map50_95 > (det.soccernet?.map50_95 ?? 0) ? bestDet : det.soccernet;
  const reid = e.reid_val, teams = e.team_separation_val, live = e.live_tracking, unseen = e.unseen_matches, number = e.jersey_certainty, vest = e.vest_recorded_sessions, today = e.vest_delivery_now;

  const rows: Row[] = [];
  if (old && now) {
    rows.push({ label: 'Tracking HOTA', before: old.HOTA * 100, after: now.HOTA * 100, note: '49 test clips' });
    rows.push({ label: 'Identity IDF1', before: old.IDF1 * 100, after: now.IDF1 * 100, note: '49 test clips' });
  }
  if (reid) rows.push({ label: 'Re-identification mAP', before: reid.colour_histogram.mAP * 100, after: reid.reid_r18.mAP * 100, note: '9 validation clips' });
  if (teams) rows.push({ label: 'Side assignment', before: teams.frame_vote.accuracy * 100, after: teams.identity_cluster.accuracy * 100, note: '9 validation clips' });
  if (trk.ball) rows.push({ label: 'Ball located (F1)', before: trk.ball['top1>=0.1 (production)'].f1 * 100, after: trk.ball['dp-path'].f1 * 100, note: '49 test clips' });
  if (det.soccernet_v2 && nowDet) {
    rows.push({ label: 'Detector mAP50-95', before: det.soccernet_v2.map50_95 * 100, after: nowDet.map50_95 * 100, note: '49 test clips' });
    rows.push({ label: 'Ball AP50', before: det.soccernet_v2.per_class.ball.ap50 * 100, after: (nowDet.per_class.ball.ap50) * 100, note: '49 test clips' });
  }

  return <div className="page">
    <div className="top"><h1>Test results</h1></div>

    {old && now && <div className="ev-grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))' }}>
      <Tile g="squad" value={`${Math.round((1 - now.IDSW / old.IDSW) * 100)}% fewer`} label={`ID switches (${old.IDSW} to ${now.IDSW})`} />
      <Tile g="eye" value={`${old.pred_ids} to ${now.pred_ids}`} label={`identities created, true ${now.gt_ids}`} />
      {teams?.live && <Tile g="kits" value={`${Math.round(teams.live.accuracy * 100)}%`} label="live side right, every player and frame" />}
      {number && <Tile g="check" value={`${Math.round(number.held_out.right * 100)}%`} label={`shirt numbers right when given (${Math.round((number.held_out.named / number.held_out.tracks) * 100)}% named)`} />}
    </div>}

    <div className="ev-grid">
      <section className="panel"><div className="panel-head"><h2>Before and after</h2></div><BeforeAfter rows={rows} /></section>

      {live && <section className="panel"><div className="panel-head"><h2>Live view</h2><span className="muted">nine clips played at 25 frames a second</span></div>
        <div className="res-live">{([['Frames a second', live.before.fps, live.after.fps, 25, 1], ['Delay, ms', live.before.latency_p50_ms, live.after.latency_p50_ms, 100, 0], ['HOTA as seen live', live.before.streaming.HOTA * 100, live.after.streaming.HOTA * 100, 100, 1]] as [string, number, number, number, number][]).map(([k, u, v, top, d]) =>
          <figure key={k}><figcaption>{k}</figcaption><div><i style={{ height: `${Math.min(1, u / top) * 100}%` }}><b>{u.toFixed(d)}</b></i><i className="now" style={{ height: `${Math.min(1, v / top) * 100}%` }}><b>{v.toFixed(d)}</b></i></div><span>before</span><span>now</span></figure>)}</div></section>}

      {unseen && <section className="panel"><div className="panel-head"><h2>A match never trained on</h2><span className="muted">{unseen.match}</span></div>
        <div className="ba">{unseen.shots.map((r: J) => <div key={r.name} className="ba-row"><span className="ba-label">{r.name}</span><span className="ba-bars"><i className="before" style={{ width: `${r.old * 100}%` }} /><i className="after" style={{ width: `${r.new * 100}%` }} /></span>
          <span className="ba-val num"><small>{Math.round(r.old * 100)}</small>{Math.round(r.new * 100)}</span></div>)}</div>
        <p className="muted" style={{ margin: '10px 0 0', fontSize: 12.5 }}>Visible pitch lines that lie on painted lines, percent. {unseen.frames_on_lines} of {unseen.frames} frames agree.</p></section>}

      {e.load_models && <section className="panel res-wide"><div className="panel-head"><h2>Injury indicator</h2><span className="muted">{e.load_models.injury.athletes} athletes, {e.load_models.injury.injuries} injuries, tested on athletes not seen in training</span></div>
        <div className="res-pair"><Roc models={e.load_models.injury.models} /><figure><Calibration rows={e.load_models.injury.reliability} /><figcaption>predicted chance against what happened</figcaption></figure></div></section>}
      {e.load_models && <section className="panel res-wide"><div className="panel-head"><h2>Soreness tomorrow</h2><span className="muted">{e.load_models.soreness.rows_test} player days of the following season</span></div>
        <div className="res-pair"><Roc models={e.load_models.soreness.models} /><figure><Calibration rows={e.load_models.soreness.reliability} /><figcaption>predicted chance against what happened</figcaption></figure></div></section>}

      {vest && <section className="panel"><div className="panel-head"><h2>Vest delivery</h2>
        <span className="muted">first prototype{today ? ' against today' : ''}</span></div>
        <div className="ba">
          <div className="ba-row"><span>Motion samples arrived</span>
            <div className="ba-bars"><i className="before" style={{ width: `${vest.imu_completeness_median * 100}%` }} />
              {today && <i className="after" style={{ width: `${today.imu_completeness_median * 100}%` }} />}</div>
            <span className="ba-val num"><small>{Math.round(vest.imu_completeness_median * 100)}%</small>{today ? `${Math.round(today.imu_completeness_median * 100)}%` : ''}</span></div>
          <div className="ba-row"><span>Median delay to the laptop</span>
            <span className="num">{(vest.transport_delay_ms_p50_median / 1000).toFixed(0)} s{today?.transport_delay_ms_p50 != null ? ` then, ${(today.transport_delay_ms_p50 / 1000).toFixed(2)} s now` : ''}</span><span /></div>
        </div>
        <p className="muted" style={{ margin: '10px 0 0', fontSize: 12.5 }}>
          {today ? `Today: ${today.readings} s of live vest data, ${today.dropped_during_run ?? 0} samples dropped, 90% of samples within ${((today.transport_delay_ms_p90 ?? 0) / 1000).toFixed(2)} s. `
            : ''}The prototype sent small uncompressed batches and lost samples on slow Wi-Fi; the vest now queues, compresses and batches them.</p></section>}
    </div>
  </div>;
};
