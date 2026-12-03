import React, { lazy, Suspense } from 'react';
import ReactDOM from 'react-dom/client';
import LandingPage from './LandingPage';
import Loading from './components/Loading';
import './index.css';

const WorkspaceApp = lazy(() => import('./WorkspaceApp'));
const ProfilePage = lazy(() => import('./pages').then(module => ({ default: module.ProfilePage })));
const ProblemsPage = lazy(() => import('./pages').then(module => ({ default: module.ProblemsPage })));
const ProblemDetailPage = lazy(() => import('./pages').then(module => ({ default: module.ProblemDetailPage })));

const path = window.location.pathname;
const App = path === '/profile' ? ProfilePage : path === '/problems' ? ProblemsPage : path.startsWith('/problems/')
  ? () => <ProblemDetailPage id={decodeURIComponent(path.slice('/problems/'.length))} />
  : path.startsWith('/app') ? WorkspaceApp : LandingPage;

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Suspense fallback={<Loading fullPage message="Opening MindLoom…" />}><App /></Suspense>
  </React.StrictMode>
);
