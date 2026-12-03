import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Glyph } from '../components/Glyph';
import { EFFORT, SPEED_NAME, speedZone } from './effort';
import { useGround } from './ground';
import { PitchTrail } from './PitchTrail';
import type { TrailPoint, VestLive } from './types';

/* A small map of our own: square tiles placed by the usual web projection, the
   path drawn over them. Tiles load only while a map view is shown. */
const TILE = 256;
type Base = 'aerial' | 'street';
const URL_OF: Record<Base, (z: number, x: number, y: number) => string> = {
  aerial: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}?blankTile=false`,
  street: (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`,
};
const CREDIT: Record<Base, string> = { aerial: 'Imagery: Esri, Maxar, Earthstar Geographics', street: 'Map: OpenStreetMap contributors' };
const project = (lat: number, lon: number, z: number) => {
  const n = TILE * 2 ** z, s = Math.sin((lat * Math.PI) / 180);
  return [((lon + 180) / 360) * n, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n] as [number, number];
};
const mPerPx = (lat: number, z: number) => (156543.034 * Math.cos((lat * Math.PI) / 180)) / 2 ** z;

export function FieldMap({ trail, position, satellites, live = true, offline = false, children }: {
  trail: TrailPoint[]; position?: VestLive['now']['position']; satellites?: number | null; offline?: boolean; live?: boolean; children?: React.ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { ground } = useGround();
  const [onPitch, setOnPitch] = useState(false);
  const [size, setSize] = useState<[number, number]>([640, 420]);
  const [base, setBase] = useState<Base>('aerial');
  const [view, setView] = useState<'path' | 'heat'>('path');
  const [zoom, setZoom] = useState<number | null>(null);
  const [drag, setDrag] = useState<[number, number]>([0, 0]);
  // the closest picture available differs by place: step out when tiles are missing
  const [native, setNative] = useState<Record<Base, number>>({ aerial: 19, street: 19 });
  const grab = useRef<[number, number, number, number] | null>(null);
  useLayoutEffect(() => {
    const el = box.current; if (!el) return;
    const ro = new ResizeObserver(() => setSize([el.clientWidth, el.clientHeight]));
    ro.observe(el); return () => ro.disconnect();
  }, []);
  const [W, H] = size;
  // the closest whole zoom that still shows the whole path, with room around it
  const fit = useMemo(() => {
    if (trail.length < 2) return 19;
    const lats = trail.map(p => p[1]), lons = trail.map(p => p[2]);
    for (let z = 20; z > 10; z--) {
      const [x1, y1] = project(Math.max(...lats), Math.min(...lons), z), [x2, y2] = project(Math.min(...lats), Math.max(...lons), z);
      if (x2 - x1 < W - 120 && y2 - y1 < H - 120) return z;
    }
    return 11;
  }, [trail, W, H]);
  const z = zoom ?? fit;
  const centre = useMemo<[number, number] | null>(() => {
    if (position && live) return [position.lat, position.lon];
    if (!trail.length) return null;
    const lats = trail.map(p => p[1]), lons = trail.map(p => p[2]);
    return [(Math.max(...lats) + Math.min(...lats)) / 2, (Math.max(...lons) + Math.min(...lons)) / 2];
  }, [position, live, trail]);
  useEffect(() => { setDrag([0, 0]); }, [z, live]);

  if (!centre) return <div className={`fieldmap searching ${offline ? 'off' : ''}`} ref={box}>
    <svg viewBox="0 0 200 200" aria-hidden="true"><circle cx="100" cy="100" r="30" /><circle cx="100" cy="100" r="60" /><circle cx="100" cy="100" r="90" /><path d="M100,100L100,10A90,90 0 0 1 178,55Z" className="sweep" /></svg>
    <div><b>{offline ? 'The vest is off' : 'Looking for satellites'}</b><span>{offline ? 'Switch it on and wait for its light' : satellites ? `${satellites} in view` : 'Take the vest outside, under open sky'}</span></div>
    {children}
  </div>;

  if (ground && onPitch) return <div className="fieldmap onpitch" ref={box}>
    <PitchTrail ground={ground} trail={trail} position={live ? position : undefined} view={view} />
    <div className="map-tools"><div className="seg" role="group" aria-label="Show">{(['path', 'heat'] as const).map(v => <button key={v} aria-pressed={view === v} onClick={() => setView(v)}>{v === 'path' ? 'Path' : 'Heat'}</button>)}</div>
      <div className="seg" role="group" aria-label="Ground"><button onClick={() => setOnPitch(false)}>Aerial</button><button aria-pressed>Pitch</button></div></div>
    {children}
  </div>;

  const [cx, cy] = project(centre[0], centre[1], z), ox = cx - W / 2 - drag[0], oy = cy - H / 2 - drag[1];
  const nz = Math.min(z, native[base]), k = 2 ** (z - nz), ts = TILE * k;
  const tiles: [number, number][] = [];
  for (let ty = Math.floor(oy / ts); ty * ts < oy + H; ty++) for (let tx = Math.floor(ox / ts); tx * ts < ox + W; tx++) if (ty >= 0 && ty < 2 ** nz) tiles.push([tx, ty]);
  const pt = (p: TrailPoint) => { const [x, y] = project(p[1], p[2], z); return [x - ox, y - oy] as [number, number]; };
  const pts = trail.map(pt);
  const mpp = mPerPx(centre[0], z), bar = [5, 10, 20, 50, 100, 200].find(m => m / mpp >= 56) ?? 500;
  const me = position && live ? (() => { const [x, y] = project(position.lat, position.lon, z); return [x - ox, y - oy] as [number, number]; })() : pts[pts.length - 1];
  // where the player spent their time, in four-metre squares
  const cells = new Map<string, number>(); const cell = 4 / mpp;
  if (view === 'heat') pts.forEach(([x, y]) => { const key = `${Math.floor((x + ox) / cell)},${Math.floor((y + oy) / cell)}`; cells.set(key, (cells.get(key) ?? 0) + 1); });
  const most = Math.max(1, ...cells.values());

  return <div className="fieldmap" ref={box}
    onPointerDown={e => { if ((e.target as HTMLElement).closest('button')) return; grab.current = [e.clientX, e.clientY, drag[0], drag[1]]; e.currentTarget.setPointerCapture(e.pointerId); }}
    onPointerMove={e => { const g = grab.current; if (g) setDrag([g[2] + e.clientX - g[0], g[3] + e.clientY - g[1]]); }}
    onPointerUp={() => { grab.current = null; }}>
    <div className="tiles" aria-hidden="true">{tiles.map(([tx, ty]) => <img key={`${base}${nz}/${tx}/${ty}`} alt="" draggable={false} referrerPolicy="strict-origin-when-cross-origin"
      src={URL_OF[base](nz, ((tx % 2 ** nz) + 2 ** nz) % 2 ** nz, ty)} style={{ width: ts + 0.5, height: ts + 0.5, transform: `translate(${tx * ts - ox}px,${ty * ts - oy}px)` }}
      onError={e => { e.currentTarget.style.visibility = 'hidden'; const at = nz; setNative(n => (n[base] === at && at > 15 ? { ...n, [base]: at - 1 } : n)); }} />)}</div>
    <svg className="overlay" width={W} height={H} role="img" aria-label="Path run, coloured by speed">
      {view === 'path' ? pts.slice(1).map((p, i) => trail[i + 1][0] - trail[i][0] <= 5 && <line key={i} x1={pts[i][0]} y1={pts[i][1]} x2={p[0]} y2={p[1]} stroke={EFFORT[speedZone(trail[i + 1][3] * 3.6)]} />)
        : [...cells].map(([key, n]) => { const [gx, gy] = key.split(',').map(Number), q = n / most;
          return <rect key={key} x={gx * cell - ox} y={gy * cell - oy} width={cell} height={cell} fill={EFFORT[Math.min(4, Math.floor(q * 5))]} opacity={0.35 + 0.5 * q} />; })}
      {me && live && <>
        {position && <circle cx={me[0]} cy={me[1]} r={Math.max(10, position.sigma_m / mpp)} className="sigma" />}
        <circle cx={me[0]} cy={me[1]} r={9} className="me" />
      </>}
    </svg>
    <div className="map-tools">
      <div className="seg" role="group" aria-label="Show">{(['path', 'heat'] as const).map(v => <button key={v} aria-pressed={view === v} onClick={() => setView(v)}>{v === 'path' ? 'Path' : 'Heat'}</button>)}</div>
      <div className="seg" role="group" aria-label="Ground">{(['aerial', 'street'] as const).map(v => <button key={v} aria-pressed={base === v} onClick={() => setBase(v)}>{v === 'aerial' ? 'Aerial' : 'Map'}</button>)}{ground && <button onClick={() => setOnPitch(true)}>Pitch</button>}</div>
    </div>
    <div className="map-zoom"><button aria-label="Zoom in" onClick={() => setZoom(Math.min(21, z + 1))}>+</button><button aria-label="Zoom out" onClick={() => setZoom(Math.max(12, z - 1))}>−</button>
      <button aria-label="Show the whole path" onClick={() => { setZoom(null); setDrag([0, 0]); }}><Glyph g="expand" size={14} /></button></div>
    <div className="map-scale"><i style={{ width: bar / mpp }} /><span>{bar} m</span></div>
    {view === 'path' && <ul className="map-key">{SPEED_NAME.map((n, i) => <li key={n}><i style={{ background: EFFORT[i] }} />{n}</li>)}</ul>}
    <small className="map-credit">{CREDIT[base]}</small>
    {children}
  </div>;
}
