export type Trace = { ok: boolean; fs?: number; values?: number[]; range?: [number, number]; beats?: number[]; lead_off?: boolean; glitches?: number; no_heartbeat?: boolean; rest_v?: number | null };

/** Live chest ECG on a paper grid, with each detected beat marked. */
export function EcgStrip({ trace }: { trace?: Trace }) {
  const W = 1000, H = 220, pad = 18;
  if (!trace?.ok || !trace.values?.length) return <div className="ecg-strip empty"><span>Waiting for the ECG</span></div>;
  // With an electrode off the AD8232 swings between its limits; drawing that is
  // noise, not a heart, so the strip says so instead.
  if (trace.lead_off) return <div className="ecg-strip empty off"><span><strong>Electrodes off</strong>Press the three pads onto the skin; the trace starts by itself.</span></div>;
  // Electrodes read "on" yet nothing heart-shaped arrives: the ECG board's
  // output is not reaching the ADC, or the board has lost power (its lead-off
  // pins then read "on" as well). Drawing the line would only show noise.
  // No heartbeat and the AD8232 output resting under ~1.2 V (half its
  // supply): the board gets well under 3 V and cannot amplify.
  if (trace.no_heartbeat && trace.rest_v != null && trace.rest_v < 1.2) return <div className="ecg-strip empty off"><span><strong>Heart sensor needs attention</strong>
    It is not getting enough power, so no heartbeat can be read. The Flash a vest page has the bench check.</span></div>;
  if (trace.no_heartbeat) return <div className="ecg-strip empty off"><span><strong>No heartbeat found</strong>
    Check the three chest pads are on firmly and the ECG cable is pushed fully in.</span></div>;
  const [lo, hi] = trace.range ?? [Math.min(...trace.values), Math.max(...trace.values)];
  const span = Math.max(hi - lo, 1), n = trace.values.length, secs = n / (trace.fs || 125);
  const x = (i: number) => (i / Math.max(n - 1, 1)) * W;
  const y = (v: number) => H - pad - ((Math.min(Math.max(v, lo), hi) - lo) / span) * (H - 2 * pad);
  const points = trace.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  return <div className={`ecg-strip ${trace.lead_off ? 'off' : ''}`}>
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Chest ECG, last ${secs.toFixed(0)} seconds, ${trace.beats?.length ?? 0} beats`}>
      {(trace.beats ?? []).map(b => <line key={b} x1={(b / secs) * W} x2={(b / secs) * W} y1={4} y2={12} className="beat" />)}
      <polyline points={points} className="trace" />
    </svg>
    <span className="ecg-scale">{secs.toFixed(0)} s</span>
  </div>;
}
