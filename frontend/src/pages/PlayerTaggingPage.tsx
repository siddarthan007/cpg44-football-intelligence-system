import { useEffect, useRef, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { Shirt } from '../components/Shirt';
import { api, apiUrl } from '../lib/api';
import { listAnalyses, type AnalysisSummary } from '../lib/analysis';

type Team = { name: string; short_name: string; color: string };
const rgbToHex = (rgb: unknown) => (Array.isArray(rgb) && rgb.length === 3 ? `#${rgb.map(v => Math.round(Number(v)).toString(16).padStart(2, '0')).join('')}` : '#706e68');
const hexToRgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));

/** CIELAB, so "how different" means how different they look. */
function lab(hex: string) {
  const [r, g, b] = hexToRgb(hex).map(v => { const c = v / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047), y = f(0.2126 * r + 0.7152 * g + 0.0722 * b), z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}
const apart = (a: string, b: string) => Math.hypot(...lab(a).map((v, i) => v - lab(b)[i]));

/** Median colour of a 9 x 9 patch: robust to a stripe, a number or a shadow. */
function patchColour(ctx: CanvasRenderingContext2D, x: number, y: number) {
  const r = 4, d = ctx.getImageData(Math.max(0, x - r), Math.max(0, y - r), 2 * r + 1, 2 * r + 1).data;
  return rgbToHex([0, 1, 2].map(c => { const v: number[] = []; for (let i = c; i < d.length; i += 4) v.push(d[i]); v.sort((a, b) => a - b); return v[v.length >> 1]; }));
}

/** Two shirts and one frame: pick a shirt, then touch that side's shirt in the picture. */
export const PlayerTaggingPage = () => {
  const [teams, setTeams] = useState<[Team, Team]>([{ name: 'Home', short_name: 'H', color: '#2251a3' }, { name: 'Away', short_name: 'A', color: '#d1492e' }]);
  const [saved, setSaved] = useState('');
  const [active, setActive] = useState<0 | 1>(0);
  const [frame, setFrame] = useState<string>();
  const [matches, setMatches] = useState<AnalysisSummary[]>([]);
  const [loupe, setLoupe] = useState<{ x: number; y: number; c: string }>();
  const [status, setStatus] = useState<{ ok: boolean; text: string }>();
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    api.teamProfiles().then(p => {
      const read = (t: unknown, d: Team): Team => { const v = t as Record<string, unknown> | undefined; return v ? { name: String(v.name ?? d.name), short_name: String(v.short_name ?? d.short_name), color: rgbToHex(v.primary_color_rgb) } : d; };
      const next: [Team, Team] = [read(p.team_1, { name: 'Home', short_name: 'H', color: '#2251a3' }), read(p.team_2, { name: 'Away', short_name: 'A', color: '#d1492e' })];
      setTeams(next); setSaved(JSON.stringify(next));
    }).catch(() => setStatus({ ok: false, text: 'The app service is not running' }));
    listAnalyses().then(rows => { const v = rows.filter(r => r.has_video); setMatches(v); if (v[0]) setFrame(f => f ?? `match:${v[0].id}`); }).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!frame || !canvas.current) return;
    let on = true;
    const draw = (src: CanvasImageSource, w: number, h: number) => {
      const c = canvas.current; if (!on || !c || !w) return;
      c.width = w; c.height = h; c.getContext('2d', { willReadFrequently: true })!.drawImage(src, 0, 0, w, h);
    };
    if (frame.startsWith('match:')) {                 // a full-size frame from the match itself
      const v = document.createElement('video'); v.muted = true; v.playsInline = true; v.preload = 'auto';
      v.onloadedmetadata = () => { v.currentTime = Math.min(3, v.duration / 3); };
      v.onseeked = () => draw(v, v.videoWidth, v.videoHeight);
      v.src = apiUrl(`/api/v1/analyses/${frame.slice(6)}/video`);
      return () => { on = false; v.removeAttribute('src'); v.load(); };
    }
    const img = new Image(); img.onload = () => draw(img, img.naturalWidth, img.naturalHeight); img.src = frame;
    return () => { on = false; };
  }, [frame]);
  const set = (k: 0 | 1, patch: Partial<Team>) => { setStatus(undefined); setTeams(t => (k === 0 ? [{ ...t[0], ...patch }, t[1]] : [t[0], { ...t[1], ...patch }])); };
  const at = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const c = canvas.current!, r = c.getBoundingClientRect();
    return patchColour(c.getContext('2d', { willReadFrequently: true })!, Math.round((e.clientX - r.left) * c.width / r.width), Math.round((e.clientY - r.top) * c.height / r.height));
  };
  const save = async () => {
    try {
      const pack = (t: Team) => ({ name: t.name, short_name: t.short_name, primary_color_rgb: hexToRgb(t.color) });
      await api.saveTeamProfiles({ team_1: pack(teams[0]), team_2: pack(teams[1]) });
      setSaved(JSON.stringify(teams)); setStatus({ ok: true, text: 'Saved' });
    } catch (err) { setStatus({ ok: false, text: err instanceof Error ? err.message : 'Not saved' }); }
  };
  const diff = apart(teams[0].color, teams[1].color), alike = diff < 25;

  return <div className="page kits-page">
    <div className="top"><h1>Kits</h1><div className="save-side">{status && <span className={status.ok ? 'state-ok' : 'state-bad'} role="status">{status.text}</span>}
      <button className="btn" disabled={JSON.stringify(teams) === saved} onClick={() => void save()}>Save kits</button></div></div>
    <div className="kit-stage">
      {([0, 1] as const).map(k => <div key={k} className={`kit-side ${active === k ? 'on' : ''}`} style={{ ['--kit' as string]: teams[k].color, order: k === 0 ? 0 : 2 }}>
        <button onClick={() => setActive(k)} aria-pressed={active === k} aria-label={`Pick the colour of ${teams[k].name}`}><Shirt colour={teams[k].color} size={190} /></button>
        <input value={teams[k].name} aria-label={`Name of side ${k + 1}`} onChange={e => set(k, { name: e.target.value })} />
        <label className="kit-wheel"><input type="color" value={teams[k].color} onChange={e => set(k, { color: e.target.value })} />Adjust</label>
      </div>)}
      <div className="kit-mid" style={{ order: 1 }}><span>v</span><div className={`kit-apart ${alike ? 'bad' : ''}`}><i style={{ width: `${Math.min(100, diff)}%` }} /></div><small>{alike ? 'Too alike: the app may mix the sides up' : diff < 45 ? 'Fairly different' : 'Easy to tell apart'}</small></div>
    </div>
    <section className="kit-pick" aria-label="Pick from a frame">
      <div className="kit-canvas" onMouseLeave={() => setLoupe(undefined)}>
        {frame ? <canvas ref={canvas} onClick={e => { set(active, { color: at(e) }); setActive(active === 0 ? 1 : 0); }}
          onMouseMove={e => { const r = e.currentTarget.parentElement!.getBoundingClientRect(); setLoupe({ x: e.clientX - r.left, y: e.clientY - r.top, c: at(e) }); }} />
          : <div className="empty"><Glyph g="camera" size={30} />Add a picture from your match</div>}
        {loupe && <span className="loupe" style={{ left: loupe.x, top: loupe.y, background: loupe.c }} />}
        {frame && <span className="kit-tip"><i style={{ background: teams[active].color }} />Touch a {teams[active].name} shirt</span>}
      </div>
      <div className="kit-frames">{matches.slice(0, 5).map(m => { const u = `match:${m.id}`; return <button key={m.id} aria-pressed={frame === u} onClick={() => setFrame(u)} title={m.name}><img src={apiUrl(`/api/v1/analyses/${m.id}/thumb`)} alt={m.name} /></button>; })}
        <label className="kit-own"><input type="file" accept="image/*" hidden onChange={e => { const f = e.target.files?.[0]; if (f) setFrame(URL.createObjectURL(f)); }} /><Glyph g="upload" size={18} />Own picture</label></div>
    </section>
  </div>;
};
