/* One scale for effort, used for speed, heart rate and load alike: the deeper
   the colour, the harder the work. Each step is darker than the one before, so
   the order also reads in grey. */
export const EFFORT = ['#d3ecc4', '#f5dc6b', '#f5a742', '#e2582d', '#a51e3c'] as const;
export const EFFORT_INK = ['#17301a', '#3a2e00', '#3d1f00', '#ffffff', '#ffffff'] as const;
export const SPEED_FROM = [0, 7.2, 14.4, 19.8, 25.2];
export const SPEED_NAME = ['Walk', 'Jog', 'Run', 'High speed', 'Sprint'];
export const HEART_FROM = [0.5, 0.6, 0.7, 0.8, 0.9];
export const HEART_NAME = ['Very light', 'Light', 'Moderate', 'Hard', 'Maximum'];

export const speedZone = (kmh: number) => { let z = 0; SPEED_FROM.forEach((f, i) => { if (kmh >= f) z = i; }); return z; };
/** -1 below half of maximum. */
export const heartZone = (bpm: number, max: number) => Math.min(4, Math.floor((bpm / max - 0.5) * 10));
/** Body load a minute. A trunk swinging 0.25 g at two steps a second (a walk) gives about 1, 1.5 g at
    2.8 steps (a run) about 10; the steps between are provisional until the field test. */
export const loadZone = (perMin: number) => (perMin < 3 ? 0 : perMin < 6 ? 1 : perMin < 9 ? 2 : perMin < 13 ? 3 : 4);

export const mmss = (s: number) => {
  const t = Math.max(0, Math.round(s)), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), ss = t % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${m}:${String(ss).padStart(2, '0')}`;
};
export const metres = (m: number) => (m >= 1000 ? [(m / 1000).toFixed(2), 'km'] : [`${Math.round(m)}`, 'm']) as [string, string];
