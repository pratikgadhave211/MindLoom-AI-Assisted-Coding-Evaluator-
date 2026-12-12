import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, ArrowUpRight, CalendarDays, Check, Code2, FileText, Flame, Search, Sparkles } from 'lucide-react';
import { createWorkspaceApi } from './workspaceApi';
import SubmissionReport from './components/SubmissionReport';
import Loading from './components/Loading';
import Brand from './components/Brand';
import './product.css';

const api = createWorkspaceApi('');
const resultLabel = { passed: 'Solved', partially_passed: 'Partially passed', not_passed: 'Not passed', could_not_evaluate: 'Could not evaluate' };

function Header({ current, signedIn }) {
  async function signOut() {
    try {
      const response = await fetch('/agent-api/auth/logout', { method: 'POST', credentials: 'same-origin' });
      if (response.ok) { sessionStorage.removeItem('workspace_attempt'); window.location.assign('/'); }
    } catch { /* Keep the user on the page if the server is unavailable. */ }
  }
  return <header className="product-header"><a href="/" className="product-logo" aria-label="MindLoom home"><Brand /></a>
    <nav aria-label="Main navigation"><a className={current === 'problems' ? 'active' : ''} href="/problems">Challenges</a><a className={current === 'profile' ? 'active' : ''} href="/profile">Profile</a></nav>
    {signedIn && <button type="button" onClick={signOut} className="product-signout">Sign out</button>}</header>;
}

function Shell({ current, children, signedIn = false }) {
  return <div className="product-page"><Header current={current} signedIn={signedIn} /><main className="product-main">{children}</main><footer className="product-footer"><span>MindLoom <span className="product-dot">✳</span></span><span>Practice the way you build.</span></footer></div>;
}

function useData(load) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { let active = true; load().then(value => { if (active) setData(value); }).catch(error => { if (active) setError(error.status === 401 ? 'Please sign in to continue.' : error.message || 'Could not load this page.'); }); return () => { active = false; }; }, []);
  return { data, error };
}

function PageState({ error }) {
  if (!error) return <Loading message="Loading your page…" />;
  const needsLogin = error === 'Please sign in to continue.';
  return <section className="product-state"><span className="product-eyebrow">MINDLOOM / ACCOUNT</span><h1>{error || 'One moment.'}</h1><p>{needsLogin ? 'Sign in to see your challenges and progress.' : error ? 'Please try again in a moment.' : 'Getting everything ready for you.'}</p>{needsLogin && <a className="product-button" href="/app">Go to sign in <ArrowRight size={17} /></a>}</section>;
}

function dayLabel(value) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? '—' : parsed.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
}

function Heatmap({ activity }) {
  const now = new Date();
  const end = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const days = Array.from({ length: 364 }, (_, index) => {
    const date = new Date(end - (363 - index) * 86400000).toISOString().slice(0, 10);
    return { date, count: activity[date] || 0 };
  });
  const months = [];
  for (let week = 0; week < 52; week++) {
    const month = days[week * 7].date.slice(0, 7);
    if (!months.length || months[months.length - 1].month !== month) months.push({ month, week });
  }
  return <><div className="heatmap-scroll"><div className="heatmap-months" aria-hidden="true">{months.map(({ month, week }) => <span key={month} style={{ gridColumn: week + 1 }}>{new Date(`${month}-01T00:00:00Z`).toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })}</span>)}</div><div className="heatmap" role="img" aria-label="Submission activity over the past 364 days, in UTC. Open the daily activity list for details.">
    {days.map(({ date, count }) => <span key={date} className={`heatmap-day heat-${Math.min(count, 4)}`} title={`${date}: ${count} submission${count === 1 ? '' : 's'}`} aria-label={`${date}: ${count} submissions`} />)}
  </div></div><div className="heatmap-foot"><span>Past 52 weeks · submission days · UTC</span><span className="heatmap-legend">Less <i className="heat-0" /><i className="heat-1" /><i className="heat-2" /><i className="heat-3" /><i className="heat-4" /> More</span></div><details className="activity-details"><summary>View daily activity</summary>{Object.entries(activity).length ? <ul>{Object.entries(activity).sort(([a], [b]) => b.localeCompare(a)).map(([day, count]) => <li key={day}>{day}: {count} submission{count === 1 ? '' : 's'}</li>)}</ul> : <p>No submissions yet.</p>}</details></>;
}

export function ProfilePage() {
  const { data, error } = useData(() => api.profile());
  const [report, setReport] = useState(null);
  const [pageItems, setPageItems] = useState(null);
  const [pageNumber, setPageNumber] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');
  if (!data) return <Shell current="profile"><PageState error={error} /></Shell>;
  const { user, summary, attempts, recent_submissions } = data;
  const pageSize = 5;
  const submissions = pageItems ?? recent_submissions.slice(0, pageSize);
  async function showPage(nextPage) {
    setLoadingMore(true); setMoreError('');
    try {
      const page = await api.profileSubmissions(pageSize, nextPage * pageSize);
      setPageItems(page.submissions);
      setPageNumber(nextPage);
    } catch { setMoreError('Could not load submissions. Please try again.'); }
    finally { setLoadingMore(false); }
  }
  const name = user.display_name || user.email?.split('@')[0] || 'Developer';
  const seenChallenges = new Set();
  const recentAttempts = attempts.filter(item => {
    if (seenChallenges.has(item.challenge_id)) return false;
    seenChallenges.add(item.challenge_id);
    return true;
  });
  const currentAttempt = recentAttempts.find(item => summary.challenge_status[item.challenge_id] !== 'solved');
  const latestReport = recent_submissions.find(item => item.status === 'completed');
  return <Shell current="profile" signedIn>
    <div className="page-breadcrumb"><span>YOUR SPACE</span><span>/</span><span>PROFILE</span></div>
    <section className="profile-hero"><div className="profile-identity"><div className="profile-avatar">{user.picture_url ? <img src={user.picture_url} alt="" referrerPolicy="no-referrer" /> : name[0].toUpperCase()}</div><div><p className="product-eyebrow">YOUR PRACTICE PROFILE</p><h1>{name}</h1><p className="profile-email">{user.email}</p></div></div><a href="/problems" className="profile-explore">Explore challenges <ArrowUpRight size={17} /></a></section>
    <section className="profile-stats" aria-label="Progress overview">
      <div><span>CHALLENGES SOLVED <Check size={15} /></span><strong>{summary.solved.toString().padStart(2, '0')}</strong><small>Distinct challenges</small></div>
      <div><span>ATTEMPTED <Code2 size={15} /></span><strong>{summary.attempted.toString().padStart(2, '0')}</strong><small>Challenges explored</small></div>
      <div><span>CHECKS PASSED <Sparkles size={15} /></span><strong>{summary.checks_passed_percent == null ? '—' : `${summary.checks_passed_percent}%`}</strong><small>{summary.accuracy_challenges ? `Average across ${summary.accuracy_challenges} evaluated` : 'No evaluated submissions yet'}</small></div>
      <div><span>CURRENT STREAK <Flame size={15} /></span><strong>{summary.current_streak}<small className="stat-unit"> days</small></strong><small>Submission days · UTC</small></div>
    </section>
    <div className="profile-highlights">
      <section className="profile-highlight"><div><p className="product-eyebrow">YOUR NEXT STEP</p><h2>{currentAttempt ? 'Pick up where you left off.' : 'Ready for a challenge?'}</h2><p>{currentAttempt ? currentAttempt.title : 'Explore a repository and start building with your AI partner.'}</p></div><a className="product-button" href={currentAttempt ? `/app?attempt=${encodeURIComponent(currentAttempt.id)}` : '/problems'}>{currentAttempt ? 'Resume challenge' : 'Explore challenges'} <ArrowRight size={16} /></a></section>
      <section className="profile-highlight profile-latest"><div><p className="product-eyebrow">LATEST FEEDBACK</p><h2>{latestReport ? resultLabel[latestReport.result] || 'Report ready' : 'Your first report awaits.'}</h2><p>{latestReport ? `${latestReport.title} · ${dayLabel(latestReport.created_at)}` : 'Submit a challenge to see your feedback here.'}</p></div>{latestReport && <button type="button" className="profile-report-link" onClick={() => setReport(latestReport.id)}>View report <ArrowRight size={16} /></button>}</section>
    </div>
    <section className="product-section activity-section"><div className="section-top"><div><p className="product-eyebrow">YOUR PRACTICE</p><h2>Submission <em>activity.</em></h2></div><div className="activity-meta"><strong>{summary.active_days}</strong> active days <span>·</span> <strong>{summary.longest_streak}</strong> longest streak</div></div><Heatmap activity={summary.activity} /></section>
    <div className="profile-columns"><section className="product-section"><div className="section-top"><div><p className="product-eyebrow">KEEP GOING</p><h2>Your <em>challenges.</em></h2></div><a className="product-text-link" href="/problems">View all <ArrowRight size={16} /></a></div>
      {recentAttempts.length ? <div className="product-list">{recentAttempts.map(item => <div className="product-row" key={item.id}><span className="row-icon"><Code2 size={17} /></span><div className="row-copy"><strong>{item.title}</strong><small>Started {dayLabel(item.created_at)}</small></div><span className={`status-label ${summary.challenge_status[item.challenge_id] === 'solved' ? 'success' : ''}`}>{summary.challenge_status[item.challenge_id] === 'solved' ? 'Solved' : 'In progress'}</span><a href={`/app?attempt=${encodeURIComponent(item.id)}`} className="icon-link" aria-label={`Resume ${item.title}`}><ArrowUpRight size={17} /></a></div>)}</div> : <div className="product-empty"><Code2 size={21} /><p>No challenges yet. Your first one is waiting.</p><a href="/problems">Explore challenges <ArrowRight size={15} /></a></div>}</section>
      <section className="product-section"><div className="section-top"><div><p className="product-eyebrow">THE RECAP</p><h2>Recent <em>submissions.</em></h2><p className="submission-hint">Open a submission to review its report.</p></div></div>{summary.submissions ? <><div className="submission-list" aria-busy={loadingMore}>{submissions.map(item => <button type="button" onClick={() => setReport(item.id)} className="product-row report-row submission-row" key={item.id}><span className="submission-icon"><FileText size={18} /></span><span className="row-copy"><strong>{item.title}</strong><small>{dayLabel(item.created_at)}</small></span><span className={`submission-status ${item.result === 'passed' ? 'success' : ''}`}>{resultLabel[item.result] || item.status.replaceAll('_', ' ')}</span><ArrowUpRight className="submission-arrow" size={17} /></button>)}</div><div className="submission-pagination"><span>{pageNumber * pageSize + 1}–{pageNumber * pageSize + submissions.length} of {summary.submissions}</span><div><button type="button" onClick={() => showPage(pageNumber - 1)} disabled={loadingMore || pageNumber === 0} aria-label="Previous submissions"><ArrowLeft size={16} /> Previous</button><button type="button" onClick={() => showPage(pageNumber + 1)} disabled={loadingMore || (pageNumber + 1) * pageSize >= summary.submissions}>Next <ArrowRight size={16} /></button></div></div>{moreError && <p role="alert">{moreError}</p>}</> : <div className="product-empty"><CalendarDays size={21} /><p>Your reports will appear here after your first submission.</p></div>}</section></div>
    {report && <SubmissionReport submissionId={report} fromProfile onClose={() => setReport(null)} />}
  </Shell>;
}

export function ProblemsPage() {
  const { data, error } = useData(async () => { const [list, profile] = await Promise.all([api.challenges(), api.profile()]); return { list: list.challenges, summary: profile.summary }; });
  const [search, setSearch] = useState('');
  if (!data) return <Shell current="problems"><PageState error={error} /></Shell>;
  const items = data.list.filter(item => (item.title + ' ' + item.summary).toLowerCase().includes(search.toLowerCase()));
  const solvedActive = data.list.filter(item => data.summary.challenge_status[item.id] === 'solved').length;
  return <Shell current="problems" signedIn><div className="page-breadcrumb"><span>THE PRACTICE ROOM</span><span>/</span><span>CHALLENGES</span></div><section className="problems-hero"><div><p className="product-eyebrow">YOUR PRACTICE ROOM</p><h1>Find your next <em>challenge.</em></h1><p>Choose a challenge to read the brief, then open the repository and work through it with your AI partner.</p></div><div className="problems-hero-note"><span>YOUR PROGRESS</span><strong>{solvedActive}<small> / {data.list.length}</small></strong><p>challenges solved</p></div></section>
    <div className="library-bar"><div><p className="product-eyebrow">EXPLORE THE LIBRARY</p><h2>Available challenges</h2><p className="library-hint">Select a challenge to see the problem and decide when to start.</p></div><label className="product-search"><Search size={17} /><input aria-label="Search challenges" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search challenges" /></label></div>
    <div className="challenge-list">{items.length ? items.map((item, index) => <a className="challenge-item" href={`/problems/${encodeURIComponent(item.id)}`} key={item.id}><span className="challenge-index">{String(index + 1).padStart(2, '0')}</span><span className="challenge-copy"><span className="product-eyebrow">REPOSITORY CHALLENGE</span><strong>{item.title}</strong><small>{item.summary}</small></span><span className={`status-label ${data.summary.challenge_status[item.id] === 'solved' ? 'success' : ''}`}>{data.summary.challenge_status[item.id] === 'solved' ? 'Solved' : data.summary.challenge_status[item.id] === 'attempted' ? 'In progress' : 'Not started'}</span><span className="challenge-arrow">View brief <ArrowRight size={16} /></span></a>) : <div className="product-empty">No challenges match your search.</div>}</div>
    <div className="library-close"><span>Every good fix starts with a better question.</span><a href="/profile">See your progress <ArrowRight size={16} /></a></div></Shell>;
}

export function ProblemDetailPage({ id }) {
  const { data, error } = useData(async () => { const [challenge, profile] = await Promise.all([api.challenge(id), api.profile()]); return { challenge, profile }; });
  if (!data) return <Shell current="problems"><PageState error={error} /></Shell>;
  const { challenge, profile } = data;
  const attempt = profile.attempts.find(item => item.challenge_id === id);
  const lines = challenge.question.split('\n').filter(line => line.trim() && !line.startsWith('# '));
  return <Shell current="problems" signedIn><a href="/problems" className="product-back"><ArrowLeft size={16} /> All challenges</a><div className="detail-layout"><section><p className="product-eyebrow">REPOSITORY CHALLENGE</p><h1>{challenge.title}<span className="product-dot">.</span></h1><p className="detail-summary">{challenge.summary}</p><div className="detail-brief"><p className="product-eyebrow">YOUR BRIEF</p>{lines.map((line, index) => <p key={index}>{line.replace(/`/g, '')}</p>)}</div></section><aside className="detail-sidebar"><span className="detail-badge"><Code2 size={17} /> READY WHEN YOU ARE</span><h2>Time to<br /><em>dig in.</em></h2><p>Open the repository, work with your agent, and submit when you're ready.</p><a className="product-button" href={`/app?challenge=${encodeURIComponent(id)}`}>Start challenge <ArrowRight size={16} /></a>{attempt && <a className="product-secondary" href={`/app?attempt=${encodeURIComponent(attempt.id)}`}>Resume latest attempt <ArrowUpRight size={15} /></a>}<small>Your work opens in its own workspace.</small></aside></div></Shell>;
}
