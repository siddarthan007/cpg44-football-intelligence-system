import { useMemo, useRef, useState } from 'react';
import type { Analysis, AnalysisEvent } from '../lib/analysis';
import { clock, TEAM_HEX } from '../lib/analysis';
import { Glyph, type GlyphName } from './Glyph';

interface Props { analysis: Analysis; t: number; onSeek: (t: number) => void; focus?: string; onEvent?: (e: AnalysisEvent) => void; playing: boolean; onToggle: () => void; rate: number; onRate: (r: number) => void }

const MARK: Record<string, { g: GlyphName; label: string }> = { shot: { g: 'target', label: 'Shot' }, turnover: { g: 'undo', label: 'Ball won' }, sprint: { g: 'run', label: 'Sprint' }, pass: { g: 'fwd', label: 'Pass' } };

/** The whole match in one bar: who has the ball is the bar itself, how hard each side
    runs rises and falls around it, and what happened stands above it. */
export function MatchStrip({ analysis, t, onSeek, focus, onEvent, playing, onToggle, rate, onRate }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const dur = Math.max(analysis.match.duration_s, 1), at = (s: number) => `${(Math.min(dur, Math.max(0, s)) / dur) * 100}%`;
  const control = useMemo(() => {
    const out: { a: number; b: number; team: number }[] = [], fr = analysis.timeline.frames;
    for (let i = 0; i < fr.length; i++) {
      const s = fr[i], e = fr[i + 1]?.t ?? s.t + 1 / analysis.timeline.rate_hz, last = out[out.length - 1];
      if (last && last.team === s.pos && Math.abs(last.b - s.t) < 1e-6) last.b = e; else out.push({ a: s.t, b: e, team: s.pos });
    }
    return out.filter(r => r.team);
  }, [analysis]);
  const wave = useMemo(() => {
    const fr = analysis.timeline.frames, n = Math.min(160, Math.max(24, Math.round(dur * 1.5))), rows: [number, number, number][] = [];
    for (let k = 0; k < n; k++) {
      const seg = fr.filter(f => f.t >= (k / n) * dur && f.t < ((k + 1) / n) * dur);
      const mean = (team: number) => { const v = seg.flatMap(s => s.p.filter(p => p[3] === team && p[4] != null).map(p => p[4]!)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : 0; };
      rows.push([(k + 0.5) / n, mean(1), mean(2)]);
    }
    // a three-point mean, so the line shows spells of running and not single frames
    return rows.map((r, i) => [r[0], ...[1, 2].map(c => (rows[Math.max(0, i - 1)][c] + r[c] + rows[Math.min(n - 1, i + 1)][c]) / 3)] as [number, number, number]);
  }, [analysis, dur]);
  const top = Math.max(4, ...wave.flatMap(r => [r[1], r[2]]));
  const area = (c: 1 | 2) => `M0,30 ${wave.map(r => `L${(r[0] * 1000).toFixed(1)},${(c === 1 ? 30 - (r[1] / top) * 28 : 30 + (r[2] / top) * 28).toFixed(1)}`).join(' ')} L1000,30Z`;
  const seek = (x: number) => { const r = ref.current?.getBoundingClientRect(); if (r) onSeek(Math.max(0, Math.min(dur, ((x - r.left) / r.width) * dur))); };
  const events = analysis.events.filter(e => e.t != null && e.type !== 'ball_unseen' && (MARK[e.type] || ['check', 'confirmed', 'dismissed'].includes(e.status)));
  const ticks = Array.from({ length: 7 }, (_, i) => (dur * i) / 6);
  return <section className="scrub" aria-label="Match timeline">
    <div className="scrub-play">
      <button className="icon-btn" onClick={() => onSeek(Math.max(0, t - 5))} aria-label="Back 5 seconds"><Glyph g="back" size={18} /></button>
      <button className="playbtn" onClick={onToggle} aria-label={playing ? 'Pause' : 'Play'}><Glyph g={playing ? 'pause' : 'play'} size={24} /></button>
      <button className="icon-btn" onClick={() => onSeek(Math.min(dur, t + 5))} aria-label="Forward 5 seconds"><Glyph g="fwd" size={18} /></button>
      <time><b>{clock(t)}</b>{clock(dur)}</time>
      <div className="seg" role="group" aria-label="Speed">{[0.25, 0.5, 1, 2].map(r => <button key={r} aria-pressed={rate === r} onClick={() => onRate(r)}>{r}×</button>)}</div>
    </div>
    <div className="scrub-body">
      <div className="scrub-marks">{events.map(e => {
        const check = ['check', 'confirmed', 'dismissed'].includes(e.status), m = MARK[e.type];
        return <button key={e.id} className={`mark ${check ? `check ${e.status}` : e.type} ${focus === e.id ? 'sel' : ''}`} style={{ left: at(e.t!), ['--c' as string]: check ? undefined : TEAM_HEX[e.team] ?? TEAM_HEX[0] }}
          title={check ? e.detail ?? 'To check' : `${m.label}, ${clock(e.t!)}${e.type === 'pass' && e.speed_kmh ? `, ${e.speed_kmh} km/h` : e.type === 'shot' && e.breakdown?.shot_speed_kmh ? `, ${e.breakdown.shot_speed_kmh} km/h` : ''}`} aria-label={check ? `To check at ${clock(e.t!)}` : `${m.label} at ${clock(e.t!)}`} onClick={() => { onEvent?.(e); onSeek(e.t!); }}>
          <Glyph g={check ? 'eye' : m.g} size={14} /></button>; })}</div>
      <div ref={ref} className="scrub-track" role="slider" tabIndex={0} aria-label="Match time" aria-valuemin={0} aria-valuemax={dur} aria-valuenow={t} aria-valuetext={clock(t)}
        onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); seek(e.clientX); }}
        onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); setHover(((e.clientX - r.left) / r.width) * dur); if (e.buttons === 1) seek(e.clientX); }}
        onPointerLeave={() => setHover(null)}
        onKeyDown={e => { if (e.key === 'ArrowRight') onSeek(Math.min(dur, t + (e.shiftKey ? 10 : 1))); if (e.key === 'ArrowLeft') onSeek(Math.max(0, t - (e.shiftKey ? 10 : 1))); }}>
        <svg viewBox="0 0 1000 60" preserveAspectRatio="none" aria-hidden="true"><path d={area(1)} fill={TEAM_HEX[1]} /><path d={area(2)} fill={TEAM_HEX[2]} /></svg>
        <div className="scrub-ctrl">{control.map((c, i) => <i key={i} style={{ left: at(c.a), width: `${((c.b - c.a) / dur) * 100}%`, background: TEAM_HEX[c.team] }} />)}</div>
        {hover != null && <span className="scrub-hover" style={{ left: at(hover) }}>{clock(hover)}</span>}
        <span className="scrub-head" style={{ left: at(t) }} />
      </div>
      <div className="scrub-ticks" aria-hidden="true">{ticks.map((s, i) => <span key={i}>{clock(s)}</span>)}</div>
    </div>
  </section>;
}
