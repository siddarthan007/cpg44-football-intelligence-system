import { useCallback, useEffect, useMemo, useState } from 'react';
import type { Analysis } from '../lib/analysis';
import { TEAM_HEX, clock } from '../lib/analysis';
import { SQUAD_MASS_KG, ZONES, physicalReport, teamTotals, type Physical } from '../lib/physical';
import { apiUrl } from '../lib/api';
import { Glyph } from './Glyph';
import { PlayerReport } from './PlayerReport';

type SortKey = 'distance' | 'rate' | 'highSpeed' | 'sprints' | 'explosive' | 'accels' | 'top' | 'peak';
const COLS: { key: SortKey; label: string; title: string }[] = [
  { key: 'distance', label: 'Distance', title: 'Metres covered while in view' },
  { key: 'rate', label: 'm/min', title: 'Work rate: metres per minute in view' },
  { key: 'highSpeed', label: 'High speed', title: 'Metres above 19.8 km/h' },
  { key: 'sprints', label: 'Sprints', title: 'Efforts above 25.2 km/h held for a second or more' },
  { key: 'explosive', label: 'Explosive', title: 'Efforts at high metabolic power (20 W/kg or more) held for a second' },
  { key: 'accels', label: 'Acc / Dec', title: 'Speed changes faster than 2 m/s², up and down' },
  { key: 'top', label: 'Top', title: 'Top speed, km/h' },
];

const MASS_KEY = 'cpg44.squadMassKg';
const km = (m: number) => (m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`);

function ZoneBar({ p, max }: { p: Physical; max: number }) {
  return <span className="zone-bar" style={{ width: `${Math.max(4, (p.distance / max) * 100)}%` }}
    title={ZONES.map((z, i) => `${z.label} ${Math.round(p.zones[i])} m`).join(', ')}>
    {ZONES.map((z, i) => p.zones[i] > 0 && <i key={z.key} style={{ flexGrow: p.zones[i], background: z.colour }} />)}
  </span>;
}

/** Speed against time with the high-speed and sprint thresholds; hover reads it out. */
function SpeedTrace({ p, duration }: { p: Physical; duration: number }) {
  const W = 320, H = 116, padL = 26, padB = 16, top = Math.max(28, Math.ceil(p.top / 5) * 5);
  const x = (t: number) => padL + (t / Math.max(duration, 1)) * (W - padL - 4);
  const y = (v: number) => (H - padB) - (v / top) * (H - padB - 6);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const path = p.trace.map(([t, v], i) => `${i ? 'L' : 'M'}${x(t).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const t = ((e.clientX - box.left) / box.width * W - padL) / (W - padL - 4) * duration;
    const near = p.trace.reduce((b, s) => Math.abs(s[0] - t) < Math.abs(b[0] - t) ? s : b, p.trace[0]);
    setHover(near);
  };
  return <figure className="speed-trace">
    <figcaption><span>Speed</span><b className="num">{hover ? `${hover[1].toFixed(1)} km/h at ${clock(hover[0])}` : `top ${p.top.toFixed(1)} km/h`}</b></figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Speed over time, top ${p.top.toFixed(1)} km/h`}
      onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
      <rect x={padL} y={y(top)} width={W - padL - 4} height={y(25.2) - y(top)} className="band sprint" />
      <rect x={padL} y={y(25.2)} width={W - padL - 4} height={y(19.8) - y(25.2)} className="band high" />
      {[0, 10, 20].filter(v => v < top).map(v => <g key={v}>
        <line x1={padL} x2={W - 4} y1={y(v)} y2={y(v)} className="grid" />
        <text x={padL - 4} y={y(v) + 3} textAnchor="end">{v}</text></g>)}
      <text x={W - 6} y={y(25.2) - 3} textAnchor="end" className="band-label">sprint</text>
      <text x={W - 6} y={y(19.8) - 3} textAnchor="end" className="band-label">high speed</text>
      <path d={path} className="line" />
      {hover && <><line x1={x(hover[0])} x2={x(hover[0])} y1={6} y2={H - padB} className="cursor" />
        <circle cx={x(hover[0])} cy={y(hover[1])} r={3.5} className="dot" /></>}
      <text x={padL} y={H - 3}>0:00</text>
      <text x={W - 4} y={H - 3} textAnchor="end">{clock(duration)}</text>
    </svg>
  </figure>;
}

export function PhysicalView({ analysis, selected, onSelect, children }: {
  analysis: Analysis; selected: number | null; onSelect: (id: number) => void; children?: React.ReactNode;
}) {
  const meta = useMemo(() => new Map(analysis.players.map(p => [p.id, p])), [analysis]);
  // energy in kcal needs body mass: a vest wearer's own weight, else the squad figure
  const [squadMass, setSquadMass] = useState(() => {
    try { const v = Number(localStorage.getItem(MASS_KEY)); return v >= 30 && v <= 150 ? v : SQUAD_MASS_KG; } catch { return SQUAD_MASS_KG; }
  });
  const [massText, setMassText] = useState(String(squadMass));
  // our squad's weights: by vest, or by shirt number when the side is our squad
  const [squad, setSquad] = useState<{ team_name: string; players: { number: number | null; vest: number | null; mass_kg?: number }[] }>();
  useEffect(() => {
    let live = true;
    fetch(apiUrl('/api/v1/squad')).then(r => r.ok ? r.json() : undefined).then(s => {
      if (!live || !s) return;
      setSquad(s);
      // with no figure chosen here yet, the squad's own average weight is the better guess
      const kg = (s.players as { mass_kg?: number }[]).map(p => p.mass_kg ?? 0).filter(v => v > 0);
      let chosen = false;
      try { chosen = localStorage.getItem(MASS_KEY) != null; } catch { /* private window */ }
      if (kg.length && !chosen) { const avg = Math.round((kg.reduce((a, b) => a + b, 0) / kg.length) * 2) / 2; setSquadMass(avg); setMassText(String(avg)); }
    }).catch(() => undefined);
    return () => { live = false; };
  }, []);
  const ownMass = useMemo(() => {
    const out = new Map<number, number>();
    if (!squad?.players.length) return out;
    const ours = squad.team_name.trim().toLowerCase();
    for (const p of analysis.players) {
      const side = analysis.teams[String(p.team) as '1' | '2']?.name?.trim().toLowerCase();
      const row = squad.players.find(r => r.mass_kg && ((p.vest != null && r.vest === p.vest) || (ours && side === ours && p.number != null && r.number === p.number)));
      if (row?.mass_kg) out.set(p.id, row.mass_kg);
    }
    return out;
  }, [squad, analysis]);
  const massOf = useCallback((id: number) => ownMass.get(id) ?? squadMass, [ownMass, squadMass]);
  const report = useMemo(() => physicalReport(analysis, massOf), [analysis, massOf]);
  const [team, setTeam] = useState<0 | 1 | 2>(0);
  const [sort, setSort] = useState<SortKey>('distance');
  const [compare, setCompare] = useState<number | null>(null);
  const weighed = ownMass.size;
  const name = (t: number) => analysis.teams[String(t) as '1' | '2']?.name ?? `Team ${t}`;
  const rows = report.players
    .filter(p => (team === 0 || p.team === team) && meta.has(p.id))
    .sort((a, b) => (sort === 'accels' ? b.accels + b.decels - a.accels - a.decels : b[sort] - a[sort]));
  const max = Math.max(1, ...report.players.map(p => p.distance));
  const pick = report.players.find(p => p.id === selected);
  const pickMeta = pick ? meta.get(pick.id) : undefined;
  const comparePick = compare != null && compare !== selected ? report.players.find(p => p.id === compare) : undefined;
  const duration = analysis.match.duration_s;
  const totals = ([1, 2] as const).map(t => ({ t, ...teamTotals(report.players.filter(p => p.team === t)) }));

  // three plain observations, the way a sports scientist would open a report
  const notes: { who: number; text: React.ReactNode }[] = [];
  const named = report.players.filter(p => meta.has(p.id) && p.minutes > 0.25);
  if (named.length) {
    const peak = named.reduce((b, p) => p.peak > b.peak ? p : b);
    notes.push({ who: peak.id, text: <><b>{meta.get(peak.id)!.label}</b> had the most intense spell: <b>{Math.round(peak.peak)} m/min</b> over {report.peakWindow} s.</> });
    const fast = named.reduce((b, p) => p.top > b.top ? p : b);
    if (fast.id !== peak.id) notes.push({ who: fast.id, text: <><b>{meta.get(fast.id)!.label}</b> was the quickest, at <b>{fast.top.toFixed(1)} km/h</b>.</> });
    const [h1, h2] = totals.map(t => t.highSpeed);
    if (Math.max(h1, h2) > 0 && Math.abs(h1 - h2) / Math.max(h1, h2) >= 0.15) {
      const [w, l] = h1 > h2 ? [1, 2] : [2, 1];
      notes.push({ who: -w, text: <><b>{name(w)}</b> did more running at high speed: <b>{Math.round(Math.max(h1, h2))} m</b> to {Math.round(Math.min(h1, h2))} m for {name(l)}.</> });
    }
  }

  if (!report.players.length) return <div className="empty"><Glyph g="run" size={30} />No movement to report in this footage</div>;
  return <div className="physical">
    {notes.length > 0 && <ul className="stand-out" aria-label="What stands out">{notes.map((n, i) => <li key={i}>
      {n.who > 0 ? <button className="link-btn" onClick={() => onSelect(n.who)}>{n.text}</button> : <span>{n.text}</span>}</li>)}</ul>}
    <div className="table-scroll"><table className="team-output" aria-label="Team physical output">
      <thead><tr><th>Team</th><th>Distance</th><th>m/min</th><th>High speed</th><th>Sprints</th><th>Explosive</th><th>Acc / Dec</th><th>Energy</th><th>Top speed</th></tr></thead>
      <tbody>{totals.map(s => <tr key={s.t}>
        <th scope="row"><span className="team-name"><i className="dot" style={{ background: TEAM_HEX[s.t] }} />{name(s.t)}</span></th>
        <td className="num">{km(s.distance)}</td><td className="num">{Math.round(s.rate)}</td>
        <td className="num">{Math.round(s.highSpeed)} m</td><td className="num">{s.sprints}</td><td className="num">{s.explosive}</td>
        <td className="num">{s.accels} / {s.decels}</td><td className="num">{Math.round(s.energy)} kcal</td><td className="num">{s.top.toFixed(1)} km/h</td></tr>)}</tbody>
    </table></div>
    <p className="mass-note">Energy uses
      <label><input type="number" min={30} max={150} step={0.5} inputMode="decimal" value={massText} aria-label="Squad body mass in kg"
        onChange={e => { setMassText(e.target.value); const v = Number(e.target.value); if (v >= 30 && v <= 150) { setSquadMass(v); try { localStorage.setItem(MASS_KEY, String(v)); } catch { /* private window */ } } }} /> kg</label>
      body mass{weighed ? `, and their own weight from the squad for ${weighed === 1 ? 'one player' : `${weighed} players`}` : ''}.</p>

    <div className="physical-body">
      <section className="squad" aria-label="Players">
        <div className="squad-head">
          <ul className="zone-legend" aria-label="Speed zones">{ZONES.map(z => <li key={z.key}><i style={{ background: z.colour }} />{z.label}
            <small>{z.to === Infinity ? `${z.from}+` : `${z.from === 0 ? 0 : z.from}–${z.to}`}</small></li>)}<li className="unit">km/h</li></ul>
          <div className="seg" role="group" aria-label="Team">{([0, 1, 2] as const).map(k => <button key={k} aria-pressed={team === k} onClick={() => setTeam(k)}>
            {k ? <><i className="dot" style={{ background: TEAM_HEX[k] }} />{name(k)}</> : 'Both'}</button>)}</div>
        </div>
        <div className="table-scroll"><table className="squad-table">
          <thead><tr><th>Player</th><th className="zones-col">Speed zones</th>
            {COLS.map(c => <th key={c.key} className="num" title={c.title} aria-sort={sort === c.key ? 'descending' : 'none'}>
              <button onClick={() => setSort(c.key)}>{c.label}{sort === c.key && <span aria-hidden="true"> ▾</span>}</button></th>)}</tr></thead>
          <tbody>{rows.map(p => { const m = meta.get(p.id)!; return <tr key={p.id} aria-selected={selected === p.id} tabIndex={0}
            onClick={() => onSelect(p.id)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(p.id); } }}>
            <td><i className="dot" style={{ background: TEAM_HEX[p.team] }} />{m.label}{m.role === 'goalkeeper' ? <small> GK</small> : null}</td>
            <td className="zones-col"><ZoneBar p={p} max={max} /></td>
            <td className="num">{Math.round(p.distance)}</td><td className="num">{Math.round(p.rate)}</td>
            <td className="num">{Math.round(p.highSpeed)}</td><td className="num">{p.sprints || ''}</td><td className="num">{p.explosive || ''}</td>
            <td className="num">{p.accels || p.decels ? `${p.accels} / ${p.decels}` : ''}</td><td className="num">{p.top.toFixed(1)}</td>
          </tr>; })}</tbody>
        </table></div>
      </section>

      <aside className="panel player-physical" aria-label="Player detail">
        {!pick || !pickMeta ? <div className="empty"><Glyph g="run" size={28} />Pick a player for their match report</div> : <>
          <PlayerReport analysis={analysis} report={report} p={pick} compare={comparePick} onCompare={setCompare}
            activity={<SpeedTrace p={pick} duration={duration} />} />
          {children}
        </>}
      </aside>
    </div>
  </div>;
}
