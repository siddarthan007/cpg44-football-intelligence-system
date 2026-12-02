import { useEffect, useMemo, useState } from 'react';
import { Shirt } from '../components/Shirt';
import { api, apiUrl } from '../lib/api';

type Row = { name: string; number: number | null; position: string | null; vest: number | null; mass_kg?: number | null; age?: number | null; hr_max?: number | null };
type Squad = { team_name: string; players: Row[] };

const LINES = [['FW', 'Forwards'], ['MF', 'Midfield'], ['DF', 'Defence'], ['GK', 'Goalkeepers']] as const;
const blank = (position: string | null): Row => ({ name: '', number: null, position, vest: null });
const hex = (rgb: unknown) => (Array.isArray(rgb) && rgb.length === 3 ? `#${rgb.map(v => Math.round(Number(v)).toString(16).padStart(2, '0')).join('')}` : null);

/** The squad as a team sheet: shirts stand where they play; pick one to edit the player. */
export const PlayerMappingPage = () => {
  const [squad, setSquad] = useState<Squad>({ team_name: '', players: [] });
  const [saved, setSaved] = useState('');
  const [pick, setPick] = useState<number | null>(null);
  const [status, setStatus] = useState<{ ok: boolean; text: string }>();
  const [kit, setKit] = useState('#ffffff');
  useEffect(() => {
    fetch(apiUrl('/api/v1/squad')).then(r => r.json()).then((s: Squad) => { setSquad(s); setSaved(JSON.stringify(s)); }).catch(() => setStatus({ ok: false, text: 'The app service is not running' }));
  }, []);
  // the shirt takes our side's saved kit colour once the team names match
  useEffect(() => {
    const ours = squad.team_name.trim().toLowerCase();
    if (!ours) return;
    api.teamProfiles().then(p => {
      const side = [p.team_1, p.team_2].find(t => String((t as { name?: string })?.name ?? '').trim().toLowerCase() === ours) as { primary_color_rgb?: unknown } | undefined;
      setKit(hex(side?.primary_color_rgb) ?? '#ffffff');
    }).catch(() => undefined);
  }, [squad.team_name]);

  const rows = squad.players;
  const clash = useMemo(() => {
    const seen = new Map<string, number>();
    rows.forEach(r => { if (r.number != null) seen.set(`n${r.number}`, (seen.get(`n${r.number}`) ?? 0) + 1); if (r.vest != null) seen.set(`v${r.vest}`, (seen.get(`v${r.vest}`) ?? 0) + 1); });
    return seen;
  }, [rows]);
  const bad = [...clash.values()].some(v => v > 1);
  const set = (i: number, patch: Partial<Row>) => { setStatus(undefined); setSquad({ ...squad, players: rows.map((r, k) => (k === i ? { ...r, ...patch } : r)) }); };
  const add = (position: string | null) => { setSquad({ ...squad, players: [...rows, blank(position)] }); setPick(rows.length); };
  const remove = (i: number) => { setSquad({ ...squad, players: rows.filter((_, k) => k !== i) }); setPick(null); };
  const int = (v: string, max: number) => (v === '' || !Number.isFinite(Number(v)) ? null : Math.max(0, Math.min(max, Math.round(Number(v)))));
  const dec = (v: string) => (v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const cleaned = { ...squad, players: rows.filter(r => r.name.trim()) };
  const dirty = JSON.stringify(cleaned) !== saved;
  const save = async () => {
    const r = await fetch(apiUrl('/api/v1/squad'), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cleaned) }).catch(() => undefined);
    const body = await r?.json().catch(() => ({}));
    if (!r?.ok) { setStatus({ ok: false, text: (body as { detail?: string })?.detail ?? 'Not saved' }); return; }
    setSquad(body as Squad); setSaved(JSON.stringify(body)); setPick(null); setStatus({ ok: true, text: 'Saved' });
  };
  const p = pick != null ? rows[pick] : undefined;
  const shirtBtn = (r: Row, i: number) => <button key={i} className="sheet-shirt" aria-pressed={pick === i} onClick={() => setPick(pick === i ? null : i)}>
    <Shirt colour={kit} number={r.number} vest={r.vest != null} size={78} /><span>{r.name || 'New player'}</span></button>;
  const placed = new Set<string | null>(LINES.map(l => l[0]));

  return <div className="page squad-page">
    <div className="top"><input className="team-name" aria-label="Team name" placeholder="Your team" value={squad.team_name} onChange={e => setSquad({ ...squad, team_name: e.target.value })} />
      <div className="save-side">{status && <span className={status.ok ? 'state-ok' : 'state-bad'} role="status">{status.text}</span>}
        <button className="btn" disabled={!dirty || bad} onClick={() => void save()}>Save squad</button></div></div>
    <div className={`sheet ${p ? 'editing' : ''}`}>
      <section className="sheet-pitch" aria-label="Team sheet">
        <svg className="sheet-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="M2 2H98V98H2ZM2 8H98M30 98V84H70V98M41 98V93H59V98" /></svg>
        {LINES.map(([key, label]) => <div key={key} className="sheet-line"><h2>{label}</h2>
          <div>{rows.map((r, i) => (r.position === key ? shirtBtn(r, i) : null))}
            <button className="sheet-add" onClick={() => add(key)} aria-label={`Add to ${label.toLowerCase()}`}>+</button></div></div>)}
        {rows.some(r => !placed.has(r.position)) && <div className="sheet-line bench"><h2>No position</h2><div>{rows.map((r, i) => (placed.has(r.position) ? null : shirtBtn(r, i)))}</div></div>}
      </section>
      {p && pick != null ? <aside className="player-edit" aria-label="Player">
        <div className="pe-shirt"><Shirt colour={kit} number={p.number} size={150} vest={p.vest != null} /></div>
        <input className="pe-name" autoFocus value={p.name} placeholder="Player name" aria-label="Name" onChange={e => set(pick, { name: e.target.value })} />
        <div className="seg" role="group" aria-label="Position">{['GK', 'DF', 'MF', 'FW'].map(k => <button key={k} aria-pressed={p.position === k} onClick={() => set(pick, { position: p.position === k ? null : k })}>{k}</button>)}</div>
        <div className="pe-grid">
          <label className={p.number != null && (clash.get(`n${p.number}`) ?? 0) > 1 ? 'bad' : ''}><span>Shirt</span><input inputMode="numeric" value={p.number ?? ''} onChange={e => set(pick, { number: int(e.target.value, 99) })} placeholder="-" /></label>
          <label className={`vestf ${p.vest != null && (clash.get(`v${p.vest}`) ?? 0) > 1 ? 'bad' : ''}`}><span>Vest</span><input inputMode="numeric" value={p.vest ?? ''} onChange={e => set(pick, { vest: int(e.target.value, 9999) })} placeholder="-" /></label>
          <label><span>Weight</span><input type="number" min={30} max={150} step={0.5} value={p.mass_kg ?? ''} onChange={e => set(pick, { mass_kg: dec(e.target.value) })} placeholder="-" /><i>kg</i></label>
          <label><span>Age</span><input type="number" min={10} max={80} value={p.age ?? ''} onChange={e => set(pick, { age: dec(e.target.value) })} placeholder="-" /></label>
          <label className="wide"><span>Tested maximum heart rate</span><input type="number" min={120} max={230} value={p.hr_max ?? ''} onChange={e => set(pick, { hr_max: dec(e.target.value) })}
            placeholder={p.age ? `${Math.round(208 - 0.7 * p.age)} from age` : '-'} /><i>bpm</i></label>
        </div>
        {bad && <p className="state-bad">A shirt or vest number is used twice.</p>}
        <div className="pe-foot"><button className="link-btn danger" onClick={() => remove(pick)}>Remove player</button><button className="btn ghost small" onClick={() => setPick(null)}>Done</button></div>
      </aside> : <aside className="sheet-side">
        <ul><li><b>{rows.filter(r => r.name.trim()).length}</b>players</li><li><b>{rows.filter(r => r.vest != null).length}</b>vests</li><li><b>{rows.filter(r => r.mass_kg).length}</b>weights</li></ul>
        <p>Pick a shirt to edit it, or press + on a line to add a player.</p>
        <p className="muted">The shirt number names a player in the video. The vest number links the player to their sensor. Weight and age set energy and heart zones.</p>
      </aside>}
    </div>
  </div>;
};
