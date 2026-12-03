import { useEffect, useRef, useState } from 'react';
import { apiUrl } from '../lib/api';
import type { TrailPoint, VestLive } from './types';

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(apiUrl(path), init);
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))) as { detail?: string }).detail ?? `HTTP ${r.status}`);
  return await r.json() as T;
}
export const sendJson = <T,>(method: string, path: string, body: unknown = {}) =>
  getJson<T>(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

/** Live vest readings four times a second; only the new part of the path is fetched. */
export function useVest() {
  const [live, setLive] = useState<VestLive>();
  const [trail, setTrail] = useState<TrailPoint[]>([]);
  const [error, setError] = useState<string>();
  const last = useRef(-1), key = useRef('');
  useEffect(() => {
    let on = true, timer = 0;
    const pull = async () => {
      try {
        const v = await getJson<VestLive>(`/api/v1/vest/live?since=${last.current}`);
        if (!on) return;
        const k = `${v.session.id ?? ''}`;
        // a new session, or a restarted reader, starts a new path
        if (k !== key.current || v.totals.duration_s + 5 < last.current) {
          key.current = k; last.current = -1; setTrail([]);
        } else if (v.trail.length) {
          last.current = v.trail[v.trail.length - 1][0];
          setTrail(t => [...t, ...v.trail]);
        }
        setLive(v); setError(undefined);
      } catch (e) { if (on) setError(e instanceof Error ? e.message : String(e)); }
      if (on) timer = window.setTimeout(() => void pull(), document.hidden ? 2000 : 250);
    };
    void pull();
    return () => { on = false; window.clearTimeout(timer); };
  }, []);
  return { live, trail, error };
}
