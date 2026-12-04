import { useCallback, useEffect, useRef, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { apiUrl } from '../lib/api';
import { mmss } from './effort';
import { getJson, sendJson } from './useVest';

type Ref = { seconds?: number; metres?: number; length_m?: number; width_m?: number; tape_cm?: number[]; video_s?: number[]; done?: boolean; strap?: { t: number; bpm: number }[] };
type Result = { ok: boolean; why?: string; [k: string]: unknown };
type Entry = { id: string; test: string; label: string; t0: number; t1: number | null; ref: Ref; note: string; result?: Result };
type Day = { day: string; info: Record<string, string>; entries: Entry[]; days: string[] };

/** What to do, what to press, and the one or two figures worth showing afterwards. */
const TESTS: { id: string; name: string; how: string; tries?: string[]; want: number; show: [string, string][] }[] = [
  { id: 'GPS', name: 'GPS standing still', how: 'Vest flat on the ground under open sky, antenna up. Ten minutes. Nobody near it.', want: 1, show: [['first_fix_s', 's to a fix'], ['scatter_95_m', 'm scatter']] },
  { id: 'PITCH', name: 'Pitch corners', how: 'Mark the pitch by its four corners first. Then measure length and width with the tape.', want: 1, show: [['corner_error_m', 'm corner error'], ['length_error_m', 'm length error']] },
  { id: 'RUN', name: '30 m runs', how: 'Two cones 30 m apart, ten metres to speed up before the first. Start at the first cone, stop at the second.', tries: ['Walk', 'Jog', 'Run', 'Sprint'], want: 20, show: [['vest_kmh', 'km/h vest'], ['reference_kmh', 'km/h stopwatch'], ['error_kmh', 'km/h error']] },
  { id: 'HEART', name: 'Heart rate', how: 'Rest 2 min, easy jog 3 min, run 5 min, recover 3 min. Type the strap reading every 30 s.', tries: ['Rest', 'Warm-up', 'Running', 'Recovery'], want: 4, show: [['coverage', 'of the time'], ['mae_bpm', 'bpm from strap']] },
  { id: 'TAPS', name: 'Taps for the clock', how: 'Player faces the camera and taps the vest 20 times, about one a second, hand clearly visible.', want: 1, show: [['found', 'taps found'], ['offset_95_ms', 'ms, 95 in 100']] },
  { id: 'WEARER', name: 'Finding the wearer', how: 'Start when live tracking is on and everyone is moving. Stop when the dashboard shows the link.', want: 3, show: [['seconds', 's']] },
  { id: 'JUMP', name: 'Jumps', how: 'Ten jumps beside the wall tape, a pause between each. Stand still before and after.', want: 1, show: [['found', 'found'], ['mae_cm', 'cm off']] },
  { id: 'BATTERY', name: 'Battery', how: 'Start when the vest leaves the charger. Stop when it dies or when you pack up.', want: 1, show: [['hours', 'h']] },
  { id: 'COACH', name: 'Coach tasks', how: 'Give the coach one task at a time from the sheet and do not help.', tries: ['Find the top speed', 'Find the hardest minute', 'Open the plan', 'Compare two players', 'Read the risk page'], want: 5, show: [['seconds', 's']] },
];
const numbers = (s: string) => s.split(/[,;\s]+/).map(Number).filter(n => Number.isFinite(n) && n > 0);
const value = (v: unknown, k: string) => (typeof v !== 'number' ? String(v ?? '--') : k === 'coverage' ? `${Math.round(v * 100)}%` : Number.isInteger(v) ? String(v) : v.toFixed(Math.abs(v) < 10 ? 2 : 1));

function Info({ day, save }: { day: Day; save: (i: Record<string, string>) => void }) {
  const [v, setV] = useState(day.info);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: e.target.value });
  return <form className="tile ft-info" onBlur={() => save(v)} onSubmit={e => { e.preventDefault(); save(v); }}>
    {([['place', 'Ground'], ['player', 'Player (initials)'], ['camera', 'Camera and height'], ['weather', 'Sky and wind'], ['notes', 'Notes']] as const).map(([k, l]) =>
      <label key={k}>{l}<input value={v[k] ?? ''} onChange={set(k)} maxLength={300} /></label>)}
  </form>;
}

/** The figures read off a tape, a stopwatch or a strap for one finished try. */
function Reference({ e, save }: { e: Entry; save: (id: string, ref: Ref) => void }) {
  const r = e.ref ?? {};
  const num = (k: keyof Ref, label: string, unit: string) => <label key={k}>{label}<input type="number" step="any" defaultValue={r[k] as number | undefined}
    onBlur={x => { const n = Number(x.target.value); if (x.target.value && n !== r[k]) save(e.id, { [k]: n } as Ref); }} /><i>{unit}</i></label>;
  const list = (k: 'tape_cm' | 'video_s', label: string) => <label key={k} className="wide">{label}<input defaultValue={(r[k] ?? []).join(', ')} onBlur={x => { const n = numbers(x.target.value); if (n.length && n.join() !== (r[k] ?? []).join()) save(e.id, { [k]: n } as Ref); }} /></label>;
  if (e.test === 'RUN') return <>{num('seconds', 'Stopwatch', 's')}</>;
  if (e.test === 'PITCH') return <>{num('length_m', 'Tape length', 'm')}{num('width_m', 'Tape width', 'm')}</>;
  if (e.test === 'JUMP') return list('tape_cm', 'Heights from the tape, cm');
  if (e.test === 'TAPS') return list('video_s', 'Seconds of each tap in the video');
  if (e.test === 'WEARER' || e.test === 'COACH') return <span className="seg" role="group" aria-label="Done">
    {[true, false].map(d => <button key={String(d)} type="button" aria-pressed={r.done === d} onClick={() => save(e.id, { done: d, seconds: e.t1 ? Math.round(e.t1 - e.t0) : undefined })}>{d ? 'Right' : 'Not right'}</button>)}</span>;
  return null;
}

type Picture = { file: string; at: number };
const PICTURE_NAMES: Record<string, string> = { 'gps_still.png': 'GPS standing still', 'runs.png': 'Speed against stopwatch', 'heart.png': 'ECG and heart rate', 'taps.png': 'Clock of vest and video', 'jumps.png': 'Jump height', 'session.png': 'Training session', 'joined_speed.png': 'Camera, GPS and joined speed' };
const pictureName = (f: string) => PICTURE_NAMES[f] ?? f.replace(/^page_/, 'Page: ').replace(/_(\d{2})(\d{2})\.png$/, ', $1:$2').replace(/_/g, ' ');

/** Graphs of the results and pictures of the pages, ready for the report. */
function Pictures({ day }: { day: string }) {
  const [rows, setRows] = useState<Picture[]>([]);
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  useEffect(() => { void getJson<{ pictures: Picture[] }>(`/api/v1/field/${day}/pictures`).then(r => setRows(r.pictures)).catch(() => setRows([])); }, [day]);
  const run = async (path: 'pictures' | 'pages') => {
    setBusy(path); setNote('');
    try {
      const r = await sendJson<{ pictures: Picture[]; missing?: { title: string; why: string }[] }>('POST', `/api/v1/field/${day}/${path}`, {});
      setRows(r.pictures);
      if (r.missing?.length) setNote(`Not drawn: ${r.missing.map(m => `${m.title} (${m.why})`).join(', ')}`);
    } catch (e) { setNote((e as Error).message); } finally { setBusy(''); }
  };
  return <section className="tile ft-pics" aria-label="Pictures">
    <header><h2>Pictures for the report</h2>
      <button className="btn" disabled={!!busy} onClick={() => void run('pictures')}>{busy === 'pictures' ? 'Drawing' : 'Draw the graphs'}</button>
      <button className="btn ghost" disabled={!!busy} onClick={() => void run('pages')}>{busy === 'pages' ? 'Taking' : 'Picture of every page'}</button>
      {rows.length > 0 && <a className="btn ghost" href={apiUrl(`/api/v1/field/${day}/pictures.zip`)}>Download all</a>}</header>
    {note && <p className="muted" role="status">{note}</p>}
    {rows.length > 0 ? <ul>{rows.map(p => <li key={p.file}><a href={apiUrl(`/api/v1/field/${day}/pictures/${p.file}`)} target="_blank" rel="noreferrer">
      <img loading="lazy" src={apiUrl(`/api/v1/field/${day}/pictures/${p.file}?v=${Math.round(p.at)}`)} alt="" /><span>{pictureName(p.file)}</span></a></li>)}</ul>
      : <p className="muted">After the tests, draw the graphs. While the player runs, take a picture of every page.</p>}
  </section>;
}

/** Marks the start and stop of every test; the figures are worked out from the recorded readings. */
export const FieldTestPage = () => {
  const [day, setDay] = useState<Day>();
  const [pick, setPick] = useState('GPS');
  const [note, setNote] = useState('');
  const [bpm, setBpm] = useState('');
  const [busy, setBusy] = useState(false);
  const [, tick] = useState(0);
  const load = useCallback(() => getJson<Day>('/api/v1/field').then(setDay).catch((e: Error) => setNote(e.message)), []);
  useEffect(() => { void load(); }, [load]);
  // opened again in the middle of the day, the page shows the test that is running, or the last one
  const opened = !!day;
  useEffect(() => { const e = day?.entries.find(x => !x.t1) ?? day?.entries.at(-1); if (e) setPick(e.test); }, [opened]);       // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const t = window.setInterval(() => tick(n => n + 1), 500); return () => window.clearInterval(t); }, []);
  const act = async (method: string, path: string, body: unknown = {}) => {
    setNote('');
    try { await sendJson(method, `/api/v1/field${path}`, body); await load(); } catch (e) { setNote((e as Error).message); }
  };
  const worked = useRef('');
  const pending = day?.entries.filter(e => e.t1 && !e.result && e.test !== 'BATTERY') ?? [];
  const key = pending.map(e => e.id + JSON.stringify(e.ref)).join();
  useEffect(() => {
    if (!day || !key || key === worked.current) return;
    const t = window.setTimeout(() => { worked.current = key; void act('POST', `/${day.day}/results`); }, 5500);
    return () => window.clearTimeout(t);
  }, [key]);       // eslint-disable-line react-hooks/exhaustive-deps
  if (!day) return <div className="vest-wait">{note ? <p className="state-bad">{note}</p> : <progress className="spinner" aria-label="Loading" />}</div>;

  const t = TESTS.find(x => x.id === pick)!, running = day.entries.find(e => !e.t1), mine = day.entries.filter(e => e.test === pick && e.t1).reverse();
  const copy = async () => {
    setBusy(true);
    try {
      await sendJson('POST', `/api/v1/field/${day.day}/results`);
      const text = await (await fetch(apiUrl(`/api/v1/field/${day.day}/report.txt`))).text();
      await navigator.clipboard.writeText(text);
      setNote('All results are copied as text'); await load();
    } catch (e) { setNote(`Could not copy: ${(e as Error).message}. Use Open as text.`); } finally { setBusy(false); }
  };
  const ref = (id: string, r: Ref) => void act('PATCH', `/${day.day}/${id}`, { ref: r });
  return <div className="ftgrid">
    <Info key={day.day} day={day} save={i => void act('PUT', '/info', i)} />
    <nav className="tile ft-list" aria-label="Tests">
      {TESTS.map(x => { const n = day.entries.filter(e => e.test === x.id && e.t1).length, on = running?.test === x.id;
        return <button key={x.id} aria-current={pick === x.id} onClick={() => setPick(x.id)} className={n >= x.want ? 'done' : ''}><span>{x.name}</span>{on ? <em className="onair on"><i />{mmss(Date.now() / 1000 - running!.t0)}</em> : <em>{n} of {x.want}</em>}</button>; })}
      <div className="ft-out"><button className="btn" disabled={busy || !day.entries.length} onClick={() => void copy()}>Copy all results</button>
        <a className="btn ghost small" href={apiUrl(`/api/v1/field/${day.day}/report.txt`)} target="_blank" rel="noreferrer">Open as text</a></div>
      {note && <p className="muted" role="status">{note}</p>}
    </nav>
    <section className="tile ft-now" aria-label={t.name}>
      <h2>{t.name}</h2><p className="ft-how">{t.how}</p>
      {running && running.test !== pick ? <p className="muted">{TESTS.find(x => x.id === running.test)?.name} is still running. Stop it first.</p>
        : running ? <div className="ft-run"><b className="clock">{mmss(Date.now() / 1000 - running.t0)}</b><span>{running.label}</span>
          {pick === 'HEART' && <form onSubmit={e => { e.preventDefault(); void act('POST', `/strap/${running.id}`, { bpm: Number(bpm) }).then(() => setBpm('')); }}>
            <label>Strap now<input type="number" min={30} max={230} value={bpm} onChange={e => setBpm(e.target.value)} autoFocus /></label><button className="btn ghost small" disabled={!bpm}>Add</button><span className="muted">{running.ref.strap?.length ?? 0} read</span></form>}
          <button className="btn stop big" onClick={() => void act('POST', `/stop/${running.id}`)}>Stop</button></div>
          : <div className="ft-start">{(t.tries ?? ['Start']).map(l => <button key={l} className="btn go big" onClick={() => void act('POST', '/start', { test: pick, label: t.tries ? l : '' })}><Glyph g="play" size={14} />{l}</button>)}</div>}
      {mine.length > 0 && <table className="ft-table"><thead><tr><th>Try</th><th>Time</th><th>Measured by hand</th><th>Result</th><th><span className="sr-only">Remove</span></th></tr></thead><tbody>
        {mine.map((e, i) => <tr key={e.id}><td>{mine.length - i}{e.label ? `. ${e.label}` : ''}</td><td className="num">{mmss(e.t1! - e.t0)}</td>
          <td className="ft-ref"><Reference e={e} save={ref} /></td>
          <td>{!e.result ? <span className="muted">{e.test === 'BATTERY' ? 'with the copy' : 'working it out'}</span> : !e.result.ok ? <span className="state-warn">{e.result.why ?? (e.test === 'WEARER' || e.test === 'COACH' ? 'mark right or not' : 'nothing found')}</span>
            : t.show.filter(([k]) => e.result![k] != null).map(([k, u]) => <span key={k} className="ft-fig"><b>{value(e.result![k], k)}</b>{u}</span>)}</td>
          <td><button className="link-btn" aria-label={`Remove try ${mine.length - i}`} onClick={() => void act('DELETE', `/${day.day}/${e.id}`)}>Remove</button></td></tr>)}
      </tbody></table>}
    </section>
    <Pictures day={day.day} />
  </div>;
};
