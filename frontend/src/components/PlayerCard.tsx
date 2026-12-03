import { useMemo, useState } from 'react';
import { PitchLines } from './BoardPitch';
import { heatPicture } from '../lib/heat';
import type { Analysis, AnalysisPlayer } from '../lib/analysis';
import { TEAM_HEX } from '../lib/analysis';
import { apiUrl } from '../lib/api';

export function PlayerCard({ analysis, player, onChange, compact }: { analysis: Analysis; player: AnalysisPlayer; onChange?: () => void; compact?: boolean }) {
  const sprints = analysis.events.filter(e => e.type === 'sprint' && e.players.includes(player.id)).length;
  const L = analysis.match.pitch_length_m, W = analysis.match.pitch_width_m;
  const heat = useMemo(() => heatPicture(player.heat), [player]);
  const [vest, setVest] = useState(player.vest != null ? String(player.vest) : '');
  const [busy, setBusy] = useState(false);
  const save = async (value: string) => {
    setBusy(true);
    await fetch(apiUrl(`/api/v1/analyses/${analysis.id}/vest`), { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ player: player.id, vest: value === '' ? null : Number(value) }) }).catch(() => undefined);
    setBusy(false);
    onChange?.();
  };
  return <div className={compact ? 'player-card compact' : 'panel player-card'}>
    {!compact && <>
      <div className="player-card-head"><i className="dot" style={{ background: TEAM_HEX[player.team], width: 12, height: 12 }} /><strong>{player.label}</strong></div>
      <dl>
        <div><dt>Distance</dt><dd>{player.distance_m.toFixed(0)}<small> m</small></dd></div>
        <div><dt>Top speed</dt><dd>{player.top_speed_kmh?.toFixed(1) ?? 'n/a'}<small> km/h</small></dd></div>
        <div><dt>High speed</dt><dd>{player.hsr_m.toFixed(0)}<small> m</small></dd></div>
        <div><dt>Sprints</dt><dd>{sprints}</dd></div>
      </dl>
    </>}
    {compact && <h3 className="pp-sub">Where they played</h3>}
    <svg className="mini-heat" viewBox={`0 0 ${L} ${W}`} role="img" aria-label={`Where ${player.label} played`}>
      <rect width={L} height={W} fill="var(--board)" />
      {heat && <image href={heat} width={L} height={W} preserveAspectRatio="none" />}
      <PitchLines L={L} W={W} kind={analysis.match.pitch_kind} />
    </svg>
    <form className="vest-tag-form" onSubmit={e => { e.preventDefault(); void save(vest); }}>
      <label htmlFor={`vest-${player.id}`}>Vest worn</label>
      <div>
        <input id={`vest-${player.id}`} inputMode="numeric" placeholder="none" value={vest} onChange={e => setVest(e.target.value.replace(/\D/g, ''))} />
        <button className="btn small" type="submit" disabled={busy || vest === (player.vest != null ? String(player.vest) : '')}>Save</button>
      </div>
      <small>{player.vest == null ? 'Tag the player wearing a vest; vest data then appears on this player.'
        : (player as AnalysisPlayer & { vest_source?: string }).vest_source === 'coach' ? 'Tagged by hand.' : 'Matched from the vest\'s own movement.'}</small>
    </form>
  </div>;
}
