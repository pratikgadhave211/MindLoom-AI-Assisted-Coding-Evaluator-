import React, { useEffect, useState } from 'react';
import { ArrowUpRight, Check, ChevronRight, Clock3, FileCode2, Sparkles, X } from 'lucide-react';
import { createWorkspaceApi } from '../workspaceApi';
import './submission-report.css';

const active = ['preparing', 'running', 'queued', 'retrying', 'testing', 'reviewing'];
const waiting = {
  preparing: 'Getting your workspace ready', running: 'Getting your workspace ready',
  queued: 'Preparing your results', retrying: 'Taking another look',
  testing: 'Checking your solution', reviewing: 'Building your feedback',
  interrupted: 'This evaluation was interrupted.', failed: 'We couldn’t complete this evaluation.',
};
const titles = {
  passed: ['All checks passed.', 'Your solution met the tested requirements.'],
  partially_passed: ['A solid step forward.', 'Some checks passed. There’s still something to explore.'],
  not_passed: ['There’s more to solve.', 'Use the checks below to guide your next attempt.'],
  could_not_evaluate: ['We couldn’t check this yet.', 'The challenge checks could not finish. Please try again.'],
};

function Metric({ label, value, detail }) {
  return <div className="sr-metric"><span>{label}</span><strong>{value ?? '—'}</strong><small>{detail}</small></div>;
}

function FeedbackGroup({ title, items }) {
  return <section className="sr-report-group"><h3>{title}</h3>
    {items?.length ? items.map((item, index) => <div className="sr-report-item" key={index}>
      <strong>{item.title}</strong><p>{item.explanation}</p>
      <small>{(item.evidence_ids || []).map((id, refIndex) => <React.Fragment key={id}>
        {refIndex > 0 && ' · '}
        <a href={`#report-evidence-${encodeURIComponent(id)}`} onClick={() => {
          const evidence = document.getElementById('report-evidence');
          if (evidence) evidence.open = true;
        }}>{id}</a>
      </React.Fragment>)}</small>
    </div>) : <p className="sr-empty">Not enough supported evidence for this section.</p>}
  </section>;
}

export default function SubmissionReport({ token, attempt, submissionId, onClose, fromProfile = false }) {
  const [submission, setSubmission] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const previous = document.activeElement;
    const closeOnEscape = event => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', closeOnEscape);
    return () => { window.removeEventListener('keydown', closeOnEscape); previous?.focus(); };
  }, [onClose]);
  useEffect(() => {
    let cancelled = false;
    let timer;
    async function refresh() {
      try {
        const api = createWorkspaceApi(token);
        const result = fromProfile ? await api.profileReport(submissionId) : await api.submission(attempt, submissionId);
        if (cancelled) return;
        setSubmission(result);
        setError('');
        if (active.includes(result.status)) timer = setTimeout(refresh, 2500);
      } catch {
        if (!cancelled) setError('Could not load your result. Close and reopen this window to retry.');
      }
    }
    refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [token, attempt, submissionId, fromProfile]);

  const report = submission?.report;
  const checks = report?.correctness || {};
  const stats = report?.statistics || {};
  const review = report?.process_review || {};
  const summary = review.summary || {};
  const generated = review.generated_report;
  const available = checks.status === 'completed' && Number.isInteger(checks.passed) && Number.isInteger(checks.total) && checks.total > 0 && checks.passed >= 0 && checks.passed <= checks.total;
  const percent = available ? Math.round(checks.passed / checks.total * 100) : null;
  const [title, description] = titles[report?.result] || titles.could_not_evaluate;
  const behavior = Array.isArray(checks.behaviors) ? checks.behaviors : [];
  const needsWork = behavior.filter(item => item.status === 'failed');
  const pending = active.includes(submission?.status);
  const tokenCount = stats.tokens?.total;
  const tokens = typeof tokenCount === 'number' ? tokenCount.toLocaleString() : '—';

  return <div className="sr-overlay" role="dialog" aria-modal="true" aria-label="Submission report">
    <section className="sr-panel">
      <header className="sr-header">
        <div className="sr-brand"><span className="sr-mark">✳</span> MINDLOOM <span className="sr-brand-divider" /> <span className="sr-muted">ATTEMPT REPORT</span></div>
        <button autoFocus className="sr-close" onClick={onClose} aria-label="Close report"><X size={19} /></button>
      </header>
      {error && <p className="sr-error" role="alert">{error}</p>}
      {!report ? <div className="sr-wait" role="status"><span className="sr-wait-icon"><Sparkles size={23} /></span><p className="sr-kicker">YOUR SUBMISSION</p><h1>{waiting[submission?.status] || 'Preparing your results'}</h1><p>{submission?.status === 'failed' || submission?.status === 'interrupted' ? 'Please return to your workspace and try again.' : 'We’re getting the evidence together. This can take a moment.'}</p><span className="sr-wait-line" /></div> : <div className="sr-content">
        <div className="sr-topline"><span className="sr-kicker"><span className="sr-dot" /> YOUR RESULTS ARE IN</span><span className="sr-topline-right">THE WORK, IN PERSPECTIVE <ArrowUpRight size={14} /></span></div>
        <div className="sr-hero">
          <div className="sr-hero-copy"><p className="sr-eyebrow">SOLUTION OVERVIEW <span> / 01</span></p><h1>{title}</h1><p>{description}</p><span className="sr-pill"><span className="sr-dot" /> {available ? checks.passed + ' OF ' + checks.total + ' BEHAVIOR CHECKS PASSED' : 'CHECKS UNAVAILABLE'}</span></div>
          <div className="sr-score" aria-label={available ? percent + ' percent of behavior checks passed' : 'Check result unavailable'}>
            <svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="50" className="sr-ring-track"/><circle cx="60" cy="60" r="50" className="sr-ring-progress" strokeDasharray={(percent || 0) * Math.PI + ' 314.16'}/></svg>
            <div className="sr-score-label"><strong>{available ? percent + '%' : '—'}</strong><span>CHECKS PASSED</span></div>
          </div>
        </div>
        <div className="sr-grid"><section className="sr-section sr-checks"><div className="sr-section-head"><div><p className="sr-eyebrow">THE DETAILS <span> / 02</span></p><h2>What was checked<span>.</span></h2></div><span className="sr-section-count">{available ? checks.passed + ' / ' + checks.total : 'UNAVAILABLE'}</span></div>
          {behavior.length ? <ul className="sr-check-list">{behavior.map((item, index) => <li key={item.name + '-' + index}><span className={'sr-check-icon ' + (item.status === 'passed' ? 'passed' : 'failed')}>{item.status === 'passed' ? <Check size={14}/> : <X size={14}/>}</span><span>{item.name}{item.priority && <small> · {item.priority} priority</small>}</span><small>{item.status === 'passed' ? 'PASSED' : 'NEEDS WORK'}</small></li>)}</ul> : <p className="sr-empty">No completed behavior checks are available for this submission.</p>}
          <div className="sr-check-footer">Visible tests <span>{checks.visible_tests?.status?.replaceAll('_', ' ') || 'unavailable'}</span><small>Candidate-controlled tests</small></div>
        </section>
        <aside className="sr-side"><div className="sr-next"><p className="sr-eyebrow"><Sparkles size={14}/> YOUR NEXT MOVE</p><h3>{needsWork.length ? 'Start here.' : available && report.result === 'passed' ? 'Keep the momentum.' : 'Take another look.'}</h3><p>{needsWork.length ? 'Review the “' + needsWork[0].name + '” behavior and inspect its related code.' : available && report.result === 'passed' ? 'Your solution passed the behavior checks. Explore the feedback below to reflect on your approach.' : 'Once the checks can run, your results will show what to investigate next.'}</p><span className="sr-next-arrow"><ArrowUpRight size={19}/></span></div>
          <div className="sr-files"><p className="sr-eyebrow"><FileCode2 size={14}/> CHANGED FILES</p>{report.changed_files?.length ? report.changed_files.map(path => <div className="sr-file" key={path}><span>{path}</span><ChevronRight size={15}/></div>) : <p className="sr-empty">No changes available.</p>}</div>
        </aside></div>
        <section className="sr-usage"><div className="sr-section-head"><div><p className="sr-eyebrow">YOUR SESSION <span> / 03</span></p><h2>Behind the result<span>.</span></h2></div><p className="sr-caption">A look at how this attempt came together.</p></div><div className="sr-metrics"><Metric label="PROMPTS" value={stats.prompts} detail="Recorded from you"/><Metric label="TOOL CALLS" value={stats.tools ? Object.values(stats.tools).reduce((a, b) => a + b, 0) : null} detail={(stats.failed_tool_calls ?? '—') + ' unsuccessful'}/><Metric label="AGENT TOKENS" value={tokens} detail={stats.tokens?.coverage === 'complete' ? 'Recorded usage' : stats.tokens?.coverage === 'partial' ? 'Partial recorded usage' : 'Usage unavailable'}/><Metric label="FILES CHANGED" value={report.changed_files?.length} detail={report.evidence_incomplete ? 'Some data may be missing' : 'In this submission'}/></div><details className="sr-evidence"><summary>View usage details <ArrowUpRight size={15}/></summary><p>Model calls: {stats.model_calls ?? 'unavailable'} · Input tokens: {stats.tokens?.input ?? 'unavailable'} · Output tokens: {stats.tokens?.output ?? 'unavailable'}</p><p>Council tokens: {review.usage?.total ?? 'unavailable'} · Report generator tokens: {review.generator_usage?.total_tokens ?? 'unavailable'} · Estimated cost: unavailable</p>{Object.entries(stats.tools || {}).map(([name, count]) => <p key={name}>{name}: {count}</p>)}</details></section>
        <section className="sr-feedback"><div className="sr-section-head"><div><p className="sr-eyebrow">LOOKING CLOSER <span> / 04</span></p><h2>Your feedback<span>.</span></h2></div><span className="sr-feedback-tag"><Sparkles size={14}/> AI-ASSISTED REVIEW</span></div>
          {review.status === 'pending' && pending && <div className="sr-feedback-wait" role="status"><Clock3 size={18}/><div><strong>Going beyond the checks.</strong><p>We’re reviewing the recorded prompts and actions behind your solution.</p></div><span className="sr-pulse"/></div>}
          {review.status === 'pending' && !pending && <p className="sr-empty">Detailed feedback could not be completed. Your check results are shown above.</p>}
          {review.status === 'unavailable' && <p className="sr-empty">{review.reason || 'Detailed feedback is unavailable.'}</p>}
          {review.status === 'partial' && <p className="sr-disclosure">Feedback is incomplete: {review.reason}</p>}
          {review.generator_status === 'unavailable' && <p className="sr-disclosure">The detailed report could not be generated. The council's available findings are shown below.</p>}
          {generated ? <>
            <p className="sr-report-overview">{generated.overview}</p>
            <div className="sr-report-grid">
              <FeedbackGroup title="Your strengths" items={generated.strengths} />
              <FeedbackGroup title="Where to improve" items={generated.improvements} />
              <FeedbackGroup title="Technical approach" items={generated.technical_feedback} />
              <FeedbackGroup title="Working with AI" items={generated.ai_collaboration_feedback} />
              <FeedbackGroup title="Verification" items={generated.verification_feedback} />
              <FeedbackGroup title="Your next steps" items={generated.next_steps} />
            </div>
            {generated.evidence_gaps?.length > 0 && <div className="sr-disclosure"><strong>What we couldn't assess</strong>{generated.evidence_gaps.map((gap, index) => <p key={index}>{gap}</p>)}</div>}
          </> : <>
            {(summary.observations || []).length > 0 && <div className="sr-findings"><h3>What we noticed</h3>{summary.observations.map((item, i) => <div className="sr-finding" key={i}><span className="sr-finding-number">{String(i + 1).padStart(2, '0')}</span><div><strong>{item.area || 'Observation'}</strong><p>{item.finding}</p><small>{(item.evidence_ids || []).join(' · ')}</small></div></div>)}</div>}
            {(summary.improvements || []).length > 0 && <div className="sr-findings"><h3>For your next attempt</h3>{summary.improvements.map((item, i) => <div className="sr-finding" key={i}><span className="sr-finding-number">↗</span><div><p>{item.suggestion}</p><small>{(item.evidence_ids || []).join(' · ')}</small></div></div>)}</div>}
            {review.status === 'ready' && !(summary.observations || []).length && !(summary.improvements || []).length && <p className="sr-empty">No supported findings were available for this attempt.</p>}
          </>}
          {(summary.unresolved || []).length > 0 && <p className="sr-disclosure">Some questions remain unresolved.</p>}
          {(report.evidence || []).length > 0 && <details className="sr-evidence" id="report-evidence"><summary>Evidence available for review <ArrowUpRight size={15}/></summary><p>These records were available to the review; they are not individual citations for each finding.</p>{report.evidence.map(item => <div id={`report-evidence-${encodeURIComponent(item.id)}`} key={item.id}><strong>{item.id}</strong><pre>{item.text}</pre></div>)}</details>}
        </section>
        {(report.evidence_incomplete || report.activity_order_incomplete) && <div className="sr-disclosure">{report.evidence_incomplete && <p>Some activity or file changes could not be fully tracked.</p>}{report.activity_order_incomplete && <p>The timing of editor and terminal activity relative to chat may be incomplete.</p>}</div>}
        <footer className="sr-footer"><span>MINDLOOM <span className="sr-mark">✳</span></span><span>BUILD. REFLECT. REPEAT.</span></footer>
      </div>}
    </section>
  </div>;
}
