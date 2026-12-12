import React, { useEffect, useRef, useState } from 'react';
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels';
import Sidebar from './components/Sidebar';
import CodeEditor from './components/CodeEditor';
import EditorTabs from './components/EditorTabs';
import AIPanel from './components/AIPanel';
import Terminal from './components/Terminal';
import SubmissionReport from './components/SubmissionReport';
import { createWorkspaceApi, listWorkspace } from './workspaceApi';
import { sessionFetch } from './sessionFetch';
import EmailAuth from './components/EmailAuth';
import Loading from './components/Loading';
import Brand from './components/Brand';
import './product.css';

export default function WorkspaceApp() {
  const [token, setToken] = useState(null);
  const [openingLink, setOpeningLink] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return Boolean(params.get('attempt') || params.get('challenge'));
  });
  const [attempt, setAttempt] = useState('');
  const [files, setFiles] = useState({});
  const [versions, setVersions] = useState({});
  const [openFiles, setOpenFiles] = useState([]);
  const [activeFile, setActiveFile] = useState(null);
  const [modified, setModified] = useState(new Set());
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [agentRunning, setAgentRunning] = useState(true);
  const [terminalOpen, setTerminalOpen] = useState(false);
  const [question, setQuestion] = useState(null);
  const [submissionId, setSubmissionId] = useState('');
  const [submissionRunning, setSubmissionRunning] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [previousAttempt, setPreviousAttempt] = useState(() => sessionStorage.getItem('workspace_previous_attempt') || '');
  const filesRef = useRef(files);
  const openFilesRef = useRef(openFiles);
  const modifiedRef = useRef(modified);
  const savedContents = useRef({});
  const openingFiles = useRef(new Set());
  const openedFromLink = useRef(false);
  filesRef.current = files;
  openFilesRef.current = openFiles;
  modifiedRef.current = modified;

  useEffect(() => {
    sessionFetch('/agent-api/auth/me').then(response => {
      setToken(response.ok ? 'signed-in' : '');
      if (!response.ok) setOpeningLink(false);
    }).catch(() => {
      setToken('');
      setOpeningLink(false);
      setMessage('Could not reach the sign-in service.');
    });
  }, []);

  useEffect(() => {
    if (!token || openedFromLink.current) return;
    const params = new URLSearchParams(window.location.search);
    const savedAttempt = params.get('attempt');
    const challenge = params.get('challenge');
    if (!savedAttempt && !challenge) return;
    openedFromLink.current = true;
    setOpeningLink(true);
    window.history.replaceState({}, '', '/app');
    if (savedAttempt) sessionStorage.setItem('workspace_attempt', savedAttempt);
    openChallenge(challenge, Boolean(savedAttempt)).finally(() => setOpeningLink(false));
  }, [token]);

  useEffect(() => {
    const warn = event => {
      if (modified.size) event.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [modified]);

  useEffect(() => {
    if (!attempt) return;
    let cancelled = false;
    setQuestion(null);
    setSubmissionId(sessionStorage.getItem(`submission-${attempt}`) || '');
    setReportOpen(false);
    createWorkspaceApi(token.trim()).question(attempt).then(result => {
      if (!cancelled) setQuestion(result);
    }).catch(() => { if (!cancelled) setMessage('Could not load the challenge question.'); });
    return () => { cancelled = true; };
  }, [attempt, token]);

  useEffect(() => {
    if (!attempt || !submissionId) { setSubmissionRunning(false); return; }
    let cancelled = false;
    let timer;
    async function checkSubmission() {
      try {
        const result = await createWorkspaceApi(token.trim()).submission(attempt, submissionId);
        if (cancelled) return;
        const running = ['preparing', 'running', 'testing', 'reviewing'].includes(result.status);
        setSubmissionRunning(running);
        if (running) timer = setTimeout(checkSubmission, 2500);
      } catch {
        if (!cancelled) { setSubmissionRunning(true); timer = setTimeout(checkSubmission, 5000); }
      }
    }
    setSubmissionRunning(true);
    checkSubmission();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [attempt, submissionId, token]);

  async function openChallenge(challengeId, resume = false) {
    if (busy) return;
    setBusy(true);
    setMessage('Opening the workspace...');
    const api = createWorkspaceApi(token.trim());
    try {
      const oldId = sessionStorage.getItem('workspace_attempt');
      const id = resume ? oldId : (await api.create(challengeId)).attempt_id;
      if (!id) throw new Error('No previous workspace is available.');
      if (resume) {
        try { await api.list(id); }
        catch (error) { if (error.status !== 404) throw error; await api.resume(id); }
      } else if (oldId && oldId !== id) {
        sessionStorage.setItem('workspace_previous_attempt', oldId);
        setPreviousAttempt(oldId);
      }
      sessionStorage.setItem('workspace_attempt', id);
      const listing = await listWorkspace(api, id);
      savedContents.current = {};
      openingFiles.current.clear();
      setFiles(listing);
      setVersions({});
      setOpenFiles([]);
      setActiveFile(null);
      setModified(new Set());
      setAgentRunning(true);
      setAttempt(id);
      setMessage('Choose a file to edit. Save with Ctrl+S.');
    } catch (error) {
      setMessage(error.message || 'Could not connect to the workspace.');
    } finally {
      setBusy(false);
    }
  }

  async function openPreviousWorkspace() {
    if (busy || agentRunning || terminalOpen || modified.size) return;
    setBusy(true);
    try {
      const api = createWorkspaceApi(token.trim());
      const id = previousAttempt;
      try { await api.list(id); }
      catch (error) { if (error.status !== 404) throw error; await api.resume(id); }
      const listing = await listWorkspace(api, id);
      sessionStorage.setItem('workspace_previous_attempt', attempt);
      sessionStorage.setItem('workspace_attempt', id);
      setPreviousAttempt(attempt);
      savedContents.current = {};
      openingFiles.current.clear();
      setFiles(listing);
      setVersions({});
      setOpenFiles([]);
      setActiveFile(null);
      setModified(new Set());
      setAgentRunning(true);
      setAttempt(id);
      setMessage('Challenge workspace opened.');
    } catch (error) {
      setMessage(error.message || 'Could not open the challenge.');
    } finally {
      setBusy(false);
    }
  }

  async function submitChallenge() {
    if (busy || submissionRunning || agentRunning || terminalOpen || modified.size || question?.challenge_id !== 'flaskr-secure-search') return;
    setBusy(true);
    const key = `submission-request-${attempt}`;
    const requestId = sessionStorage.getItem(key) || crypto.randomUUID();
    sessionStorage.setItem(key, requestId);
    try {
      const result = await createWorkspaceApi(token.trim()).submit(attempt, requestId);
      sessionStorage.removeItem(key);
      sessionStorage.setItem(`submission-${attempt}`, result.submission_id);
      setSubmissionId(result.submission_id);
      setSubmissionRunning(['preparing', 'running', 'testing', 'reviewing'].includes(result.status));
      setReportOpen(true);
      setMessage('Submission started.');
    } catch (error) {
      if (error.status && error.status < 500) sessionStorage.removeItem(key);
      setMessage(error.message || 'Could not submit. Retry to check the same request.');
    } finally {
      setBusy(false);
    }
  }

  async function openFile(path) {
    if (agentRunning) return;
    if (openFiles.includes(path)) {
      setActiveFile(path);
      return;
    }
    if (openingFiles.current.has(path)) return;
    openingFiles.current.add(path);
    try {
      const result = await createWorkspaceApi(token.trim()).read(attempt, path);
      savedContents.current[path] = result.content;
      setFiles(previous => ({ ...previous, [path]: result.content }));
      setVersions(previous => ({ ...previous, [path]: result.version }));
      setOpenFiles(previous => previous.includes(path) ? previous : [...previous, path]);
      setActiveFile(path);
      setMessage('');
    } catch (error) {
      setMessage(error.message);
    } finally {
      openingFiles.current.delete(path);
    }
  }

  function editFile(path, content) {
    setFiles(previous => ({ ...previous, [path]: content }));
    setModified(previous => {
      const next = new Set(previous);
      if (content === savedContents.current[path]) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  async function saveFile(path) {
    if (!path || busy || agentRunning || terminalOpen) return;
    const content = filesRef.current[path];
    setBusy(true);
    try {
      const result = await createWorkspaceApi(token.trim()).save(attempt, path, content, versions[path]);
      savedContents.current[path] = content;
      setVersions(previous => ({ ...previous, [path]: result.version }));
      setModified(previous => {
        const next = new Set(previous);
        if (filesRef.current[path] === content) next.delete(path);
        else next.add(path);
        return next;
      });
      setMessage(`Saved ${path}`);
    } catch (error) {
      setMessage(`Could not save ${path}: ${error.message} Your edits are still open.`);
    } finally {
      setBusy(false);
    }
  }

  function closeFile(path) {
    if (modified.has(path) && !window.confirm('Discard unsaved changes to this file?')) return;
    setOpenFiles(previous => previous.filter(item => item !== path));
    setModified(previous => { const next = new Set(previous); next.delete(path); return next; });
    setFiles(previous => ({ ...previous, [path]: null }));
    if (activeFile === path) setActiveFile(null);
  }

  function canStartAgent() {
    if (busy || openingFiles.current.size) return 'Wait for the current file operation to finish.';
    if (terminalOpen) return 'Disconnect the terminal before asking the agent.';
    if (modifiedRef.current.size) return 'Save your open changes before asking the agent.';
    return '';
  }

  async function refreshWorkspace() {
    const api = createWorkspaceApi(token.trim());
    const listing = await listWorkspace(api, attempt);
    const contents = {};
    const freshVersions = {};
    for (const path of openFilesRef.current) {
      if (modifiedRef.current.has(path) || !(path in listing)) continue;
      const result = await api.read(attempt, path);
      if (modifiedRef.current.has(path)) continue;
      contents[path] = result.content;
      freshVersions[path] = result.version;
    }
    setFiles(previous => {
      const next = { ...listing };
      for (const path of openFilesRef.current) {
        if (modifiedRef.current.has(path)) next[path] = previous[path];
        else if (path in contents) next[path] = contents[path];
        else next[path] = previous[path];
      }
      return next;
    });
    Object.assign(savedContents.current, contents);
    setVersions(previous => ({ ...previous, ...freshVersions }));
    setMessage(modifiedRef.current.size ? 'Workspace refreshed. Unsaved drafts were kept.' : 'Workspace files refreshed.');
  }

  async function refreshFiles() {
    if (busy || agentRunning) return;
    setBusy(true);
    try { await refreshWorkspace(); }
    catch (error) { setMessage(error.message); }
    finally { setBusy(false); }
  }

  if (!attempt && (token === null || openingLink)) return (
    <main className="auth-shell" aria-live="polite">
      <div className="auth-content"><Loading message={token === null ? 'Checking your session…' : 'Opening your workspace…'} /></div>
    </main>
  );

  if (!attempt) return (
    <main className="auth-shell">
      <aside className="auth-visual"><a href="/" className="auth-logo"><Brand /></a><div className="auth-visual-copy"><p>YOUR NEXT ROUND STARTS HERE</p><h1>Think clearly.<br /><em>Build together.</em></h1><span>Real repositories. Your decisions. A little help from AI.</span></div><small>THE PRACTICE ROOM / MINDLOOM</small></aside>
      <div className="auth-content"><a className="auth-back" href="/">← Back to MindLoom</a><section className="auth-card">
        <p className="auth-eyebrow">MINDLOOM / YOUR SPACE</p>
        <h1>Ready to get <em>building?</em></h1>
        <p className="auth-intro">Sign in and pick up where your curiosity takes you.</p>
        {!token && <><a href="/agent-api/auth/google/login" className="auth-google"><span>G</span> Continue with Google</a><div className="auth-divider"><span />or continue with email<span /></div><EmailAuth onSignedIn={() => setToken('signed-in')} /></>}
        {token && <div className="auth-actions"><a href="/problems" className="auth-primary">Explore challenges ↗</a><a href="/profile" className="auth-secondary">View profile ↗</a></div>}
        {message && <p role="status" className="text-sm text-ide-textMuted">{message}</p>}
      </section><small>BUILD. REFLECT. REPEAT.</small></div>
    </main>
  );

  return (
    <main className="h-screen flex flex-col bg-ide-bg text-ide-text">
      <header className="h-12 px-4 flex items-center justify-between gap-5 overflow-x-auto bg-ide-sidebar border-b border-ide-border">
        <span className="workspace-brand"><Brand /><span className="workspace-brand-label">Challenge workspace</span></span>
        <div className="flex gap-3 shrink-0">
          <button onClick={() => window.location.assign('/profile')} disabled={busy || agentRunning || terminalOpen || modified.size > 0} className="px-3 py-1 rounded border border-ide-border disabled:opacity-50">Profile</button>
          <button onClick={() => window.location.assign('/problems')} disabled={busy || agentRunning || terminalOpen || modified.size > 0} className="px-3 py-1 rounded border border-ide-border disabled:opacity-50">Challenges</button>
          {previousAttempt && <button onClick={openPreviousWorkspace} disabled={busy || agentRunning || terminalOpen || modified.size > 0} className="px-3 py-1 rounded border border-ide-border disabled:opacity-50">Previous workspace</button>}
          <button onClick={refreshFiles} disabled={busy || agentRunning} className="px-3 py-1 rounded border border-ide-border disabled:opacity-50">Refresh files</button>
          <button onClick={() => saveFile(activeFile)} disabled={!activeFile || busy || agentRunning || terminalOpen} className="px-3 py-1 rounded bg-ide-accent text-ide-bg disabled:opacity-50">Save</button>
          {submissionId && <button onClick={() => setReportOpen(true)} className="px-3 py-1 rounded border border-ide-border">Report</button>}
          <button onClick={submitChallenge} disabled={busy || submissionRunning || agentRunning || terminalOpen || modified.size > 0 || question?.challenge_id !== 'flaskr-secure-search'}
            title={question?.challenge_id !== 'flaskr-secure-search' ? 'Start the new challenge before submitting.' : modified.size ? 'Save your changes before submitting.' : terminalOpen ? 'Disconnect the terminal before submitting.' : submissionRunning ? 'Wait for the current submission.' : ''}
            className="px-3 py-1 rounded bg-ide-accent text-ide-bg disabled:opacity-50">Submit</button>
        </div>
      </header>
      <div className="flex flex-1 min-h-0 overflow-x-auto">
        <aside className="w-64 shrink-0 border-r border-ide-border overflow-auto">
          <Sidebar files={files} activeFile={activeFile} onFileSelect={openFile} section="files" readOnly />
        </aside>
        <PanelGroup direction="horizontal" className="min-w-[600px]">
        <Panel defaultSize={72} minSize={35}>
        <section className="flex flex-col h-full min-w-0">
          <EditorTabs openFiles={openFiles} activeFile={activeFile} onTabSelect={setActiveFile} onTabClose={closeFile} modifiedFiles={modified} />
          <div className="flex-1 min-h-0 flex flex-col">
            {activeFile ? <CodeEditor file={activeFile} content={files[activeFile] ?? ''}
              readOnly={agentRunning || busy} onChange={content => editFile(activeFile, content)} onSave={() => saveFile(activeFile)} />
              : <p className="p-6 text-ide-textMuted">Select a file from the explorer.</p>}
          </div>
          <Terminal token={token.trim()} attempt={attempt} agentRunning={agentRunning} onStateChange={setTerminalOpen} />
        </section>
        </Panel>
        <PanelResizeHandle className="agent-resize-handle" aria-label="Resize agent panel" />
        <Panel defaultSize={28} minSize={20} maxSize={65}>
        <AIPanel key={attempt} token={token.trim()} attempt={attempt} canStart={canStartAgent} onRunningChange={setAgentRunning} onFinish={refreshWorkspace} unsavedChanges={modified.size > 0} question={question} />
        </Panel>
        </PanelGroup>
      </div>
      <footer role="status" className="min-h-8 px-4 py-1 text-xs bg-ide-sidebar border-t border-ide-border">{message || 'Workspace connected.'}</footer>
      {reportOpen && submissionId && <SubmissionReport token={token.trim()} attempt={attempt} submissionId={submissionId} onClose={() => setReportOpen(false)} />}
    </main>
  );
}
