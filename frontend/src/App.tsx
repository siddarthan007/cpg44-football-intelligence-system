import React, { Suspense, lazy, useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { HomePage } from './pages/HomePage';
import { listAnalyses } from './lib/analysis';
import { VestPage } from './vest/VestPage';
import { VestLivePage } from './vest/VestLivePage';
import { SessionsPage, SessionPageVest } from './vest/SessionsPage';
import { GroundPage } from './vest/GroundPage';
import { RiskPage } from './vest/RiskPage';
import { VestCheckPage } from './vest/VestCheckPage';
import { FieldTestPage } from './vest/FieldTestPage';

// the camera pages carry the 3D replay and are only fetched when opened
const page = <T extends string>(load: () => Promise<Record<T, React.ComponentType>>, name: T) => lazy(() => load().then(m => ({ default: m[name] })));
const LivePage = page(() => import('./pages/LivePage'), 'LivePage');
const ReviewPage = page(() => import('./pages/ReviewPage'), 'ReviewPage');
const MatchUploadPage = page(() => import('./pages/MatchUploadPage'), 'MatchUploadPage');
const PlayerMappingPage = page(() => import('./pages/PlayerMappingPage'), 'PlayerMappingPage');
const CameraNetworkPage = page(() => import('./pages/CameraNetworkPage'), 'CameraNetworkPage');
const CameraCheckPage = page(() => import('./pages/CameraCheckPage'), 'CameraCheckPage');
const PitchSetupPage = page(() => import('./pages/PitchSetupPage'), 'PitchSetupPage');
const PlayerTaggingPage = page(() => import('./pages/PlayerTaggingPage'), 'PlayerTaggingPage');
const HardwareFlasherPage = page(() => import('./pages/HardwareFlasherPage'), 'HardwareFlasherPage');
const AdaptPage = page(() => import('./pages/AdaptPage'), 'AdaptPage');
const TrainingHubPage = page(() => import('./pages/TrainingHubPage'), 'TrainingHubPage');
const ResultsPage = page(() => import('./pages/ResultsPage'), 'ResultsPage');

const SETUP = [['cameras', 'Cameras'], ['position', 'Camera position'], ['pitch', 'Pitch'], ['kits', 'Kits'], ['vest', 'Flash a vest'], ['adapt', 'Adapt'], ['models', 'Models'], ['results', 'Test results']] as const;

const Setup = () => <div className="setup-wrap">
  <nav className="subnav wide" aria-label="Setup">{SETUP.map(([to, label]) => <NavLink key={to} to={`/setup/${to}`}>{label}</NavLink>)}</nav>
  <Outlet />
</div>;

export const App: React.FC = () => {
  const loc = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(0);
  // Same-document view transition on clicks in the bar; plain navigation where
  // the browser has none, for modified clicks, and when motion is reduced.
  const go = (e: React.MouseEvent<HTMLAnchorElement>, to: string) => {
    const d = document as Document & { startViewTransition?: (cb: () => void) => unknown };
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !d.startViewTransition
      || matchMedia('(prefers-reduced-motion: reduce)').matches || to === loc.pathname) return;
    e.preventDefault();
    d.startViewTransition(() => flushSync(() => navigate(to)));
  };
  // keyboard and screen-reader users land on the new page's heading
  const prev = React.useRef(loc.pathname);
  useEffect(() => {
    if (prev.current === loc.pathname) return;
    prev.current = loc.pathname;
    const id = requestAnimationFrame(() => { const h = document.querySelector<HTMLElement>('#main h1'); if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); } });
    return () => cancelAnimationFrame(id);
  }, [loc.pathname]);
  useEffect(() => { listAnalyses().then(rows => setOpen(rows.reduce((n, r) => n + (r.checks_pending ?? 0), 0))).catch(() => setOpen(0)); }, [loc.pathname]);

  const items: { to: string; label: string; badge?: number }[] = [
    { to: '/', label: 'Home' }, { to: '/vest', label: 'Vest' }, { to: '/live', label: 'Live match' },
    { to: '/review', label: 'Matches', badge: open }, { to: '/squad', label: 'Squad' }, { to: '/setup', label: 'Setup' },
  ];
  return <div className="app">
    <a className="skip" href="#main">Skip to content</a>
    <header className="topbar">
      <NavLink to="/" className="brand" onClick={e => go(e, '/')}><b>CPG-44</b><span>Touchline</span></NavLink>
      <nav aria-label="Main">{items.map(i => <NavLink key={i.to} to={i.to} end={i.to === '/'} onClick={e => go(e, i.to)}>
        {i.label}{i.badge ? <em aria-label={`${i.badge} to check`}>{i.badge}</em> : null}</NavLink>)}</nav>
    </header>
    <main id="main" className="desk">
      <Suspense fallback={<div className="page"><progress className="spinner" aria-label="Loading" /></div>}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/vest" element={<VestPage />}>
            <Route index element={<VestLivePage />} />
            <Route path="sessions" element={<SessionsPage />} />
            <Route path="sessions/:id" element={<SessionPageVest />} />
            <Route path="risk" element={<RiskPage />} />
            <Route path="pitch" element={<GroundPage />} />
            <Route path="check" element={<VestCheckPage />} />
            <Route path="field" element={<FieldTestPage />} />
            <Route path="setup" element={<Navigate to="/setup/vest" replace />} />
          </Route>
          <Route path="/live" element={<LivePage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/review/:id" element={<ReviewPage />} />
          <Route path="/ingest" element={<MatchUploadPage />} />
          <Route path="/squad" element={<PlayerMappingPage />} />
          <Route path="/setup" element={<Setup />}>
            <Route index element={<Navigate to="/setup/cameras" replace />} />
            <Route path="cameras" element={<CameraNetworkPage />} />
            <Route path="position" element={<CameraCheckPage />} />
            <Route path="pitch" element={<PitchSetupPage />} />
            <Route path="kits" element={<PlayerTaggingPage />} />
            <Route path="vest" element={<HardwareFlasherPage />} />
            <Route path="adapt" element={<AdaptPage />} />
            <Route path="models" element={<TrainingHubPage />} />
            <Route path="results" element={<ResultsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </main>
  </div>;
};

export default App;
