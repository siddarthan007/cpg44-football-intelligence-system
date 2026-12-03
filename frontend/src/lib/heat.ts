import { EFFORT } from '../vest/effort';

const STOPS = [[0, 0], [0.12, 0.35], [0.35, 0.62], [0.6, 0.78], [0.82, 0.88], [1, 0.94]] as const;     // value, opacity
const RGB = EFFORT.map(h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)));

/** A smooth heat picture from a coarse grid of 0 to 1, as a data address for an image. */
export function heatPicture(grid: number[][], w = 210, h = 136): string | null {
  const gy = grid.length, gx = grid[0]?.length ?? 0;
  if (!gx || typeof document === 'undefined') return null;
  // two passes of a 1-2-1 blur take the square edges off before enlarging
  let g = grid.map(r => [...r]);
  const at = (a: number[][], j: number, i: number) => a[Math.min(gy - 1, Math.max(0, j))][Math.min(gx - 1, Math.max(0, i))];
  const k = [1, 2, 1];
  g = g.map((r, j) => r.map((_, i) => { let s = 0; for (let y = -1; y <= 1; y++) for (let x = -1; x <= 1; x++) s += k[y + 1] * k[x + 1] * at(g, j + y, i + x); return s / 16; }));
  const top = Math.max(...g.flat(), 1e-9);
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const ctx = c.getContext('2d'); if (!ctx) return null;
  const img = ctx.createImageData(w, h);
  const ease = (t: number) => t * t * (3 - 2 * t);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const fx = ((x + 0.5) / w) * gx - 0.5, fy = ((y + 0.5) / h) * gy - 0.5, i = Math.floor(fx), j = Math.floor(fy), tx = ease(fx - i), ty = ease(fy - j);
    const v = ((at(g, j, i) * (1 - tx) + at(g, j, i + 1) * tx) * (1 - ty) + (at(g, j + 1, i) * (1 - tx) + at(g, j + 1, i + 1) * tx) * ty) / top;
    let o = 0; for (let s = 1; s < STOPS.length; s++) if (v <= STOPS[s][0]) { const [a, oa] = STOPS[s - 1], [b, ob] = STOPS[s]; o = oa + ((v - a) / (b - a)) * (ob - oa); break; }
    const p = Math.min(0.9999, v) * (RGB.length - 1), n = Math.floor(p), f = p - n, q = (y * w + x) * 4;
    for (let ch = 0; ch < 3; ch++) img.data[q + ch] = RGB[n][ch] * (1 - f) + RGB[n + 1][ch] * f;
    img.data[q + 3] = v < 0.03 ? 0 : o * 255;
  }
  ctx.putImageData(img, 0, 0);
  return c.toDataURL();
}

/** Which side reaches each spot first, as a soft two-colour picture. Near even is clear. */
export function controlPicture(grid: number[][], a: string, b: string, w = 210, h = 136): string | null {
  const gy = grid.length, gx = grid[0]?.length ?? 0;
  if (!gx || typeof document === 'undefined') return null;
  const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)), A = rgb(a), B = rgb(b);
  const at = (j: number, i: number) => grid[Math.min(gy - 1, Math.max(0, j))][Math.min(gx - 1, Math.max(0, i))];
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const ctx = c.getContext('2d'); if (!ctx) return null;
  const img = ctx.createImageData(w, h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const fx = ((x + 0.5) / w) * gx - 0.5, fy = ((y + 0.5) / h) * gy - 0.5, i = Math.floor(fx), j = Math.floor(fy), tx = fx - i, ty = fy - j;
    const v = (at(j, i) * (1 - tx) + at(j, i + 1) * tx) * (1 - ty) + (at(j + 1, i) * (1 - tx) + at(j + 1, i + 1) * tx) * ty;
    const q = (y * w + x) * 4, col = v >= 0.5 ? A : B;
    for (let ch = 0; ch < 3; ch++) img.data[q + ch] = col[ch];
    img.data[q + 3] = Math.min(1, Math.abs(v - 0.5) * 1.7) * 200;
  }
  ctx.putImageData(img, 0, 0);
  return c.toDataURL();
}
