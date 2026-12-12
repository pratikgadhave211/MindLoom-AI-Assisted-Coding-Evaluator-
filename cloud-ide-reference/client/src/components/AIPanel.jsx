import React, { useEffect, useRef, useState } from 'react';
import { createWorkspaceApi } from '../workspaceApi';
import { appendTimelineEvent, streamTurn } from '../agentStream';
import ChallengePanel from './ChallengePanel';
import './agent-chat.css';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// Keep commentary in the conversation and collect tool events per user turn.
function groupActivity(messages) {
  const groups = [];
  let activity = null;
  for (const message of messages) {
    if (message.role === 'user') activity = null;
    if (message.role === 'tool') {
      if (!activity) {
        activity = { role: 'activity', events: [] };
        groups.push(activity);
      }
      activity.events.push(message.content);
    } else {
      groups.push(message);
    }
  }
  return groups;
}

export default function AIPanel({ token, attempt, canStart, onRunningChange, onFinish, unsavedChanges, question }) {
  const [chats, setChats] = useState([]);
  const [selected, setSelected] = useState('');
  const [busy, setBusy] = useState(true);
  const [listError, setListError] = useState('');
  const [evaluation, setEvaluation] = useState(null);
  const [evaluationError, setEvaluationError] = useState(false);
  const storageKey = `agent-chat-${attempt}`;

  useEffect(() => {
    let cancelled = false;
    let timer;
    async function refresh() {
      try {
        const result = await createWorkspaceApi(token).predictometer(attempt);
        if (!cancelled) { setEvaluation(result); setEvaluationError(false); }
      } catch {
        if (!cancelled) { setEvaluation(null); setEvaluationError(true); }
      }
      if (!cancelled) timer = setTimeout(refresh, 5000);
    }
    refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [token, attempt]);

  async function refreshChats() {
    const items = await createWorkspaceApi(token).chats(attempt);
    setChats(items);
    return items;
  }

  useEffect(() => {
    let cancelled = false;
    refreshChats().then(items => {
      if (cancelled) return;
      const saved = sessionStorage.getItem(storageKey);
      setSelected(items.some(item => item.id === saved) ? saved : items[0]?.id || '');
    }).catch(problem => { if (!cancelled) setListError(problem.message); });
    return () => { cancelled = true; };
  }, [token, attempt]);

  function selectChat(id) {
    setBusy(true);
    sessionStorage.setItem(storageKey, id);
    setSelected(id);
  }

  async function newChat() {
    setBusy(true);
    setListError('');
    try {
      const chat = await createWorkspaceApi(token).createChat(attempt);
      setChats(items => [...items, chat]);
      selectChat(chat.id);
    } catch (problem) {
      setListError(problem.message);
      setBusy(false);
    }
  }

  return <aside className="agent-panel w-full h-full min-w-0 flex flex-col bg-ide-sidebar border-l border-ide-border">
    <ChallengePanel question={question} />
    <section className="p-3 border-b border-ide-border space-y-2" aria-label="Experimental progress evaluation">
      <div className="flex justify-between items-center text-sm">
        <h2 className="font-semibold">Predictometer</h2>
        <span>{evaluation?.status === 'assessing' ? 'Assessing…' : evaluation?.score != null ? `${evaluation.score} / 100` : 'Not enough evidence'}</span>
      </div>
      {evaluation?.score != null && <progress className="predictometer-bar w-full" value={evaluation.score} max="100" aria-label="Experimental progress score" />}
      <details className="predictometer-details">
      <summary>Details</summary>
      <p className="text-xs text-ide-textMuted">Experimental progress signal, not a probability of success.</p>
      {evaluation && <>
        <p className="text-xs text-ide-textMuted">Prompts: {evaluation.prompt_count} / {evaluation.prompt_limit} (limit not enforced)</p>
        <p className="text-xs text-ide-textMuted">Prompt: {evaluation.components.direction.status} · Code: {evaluation.components.comparison.status} · Rules: {evaluation.components.rules.status}</p>
        {evaluation.coverage_reasons?.includes('command_activity') && <p className="text-xs text-ide-textMuted">Some command activity may not be tracked.</p>}
        {evaluation.coverage_reasons?.includes('terminal_activity') && <p className="text-xs text-ide-textMuted">Some terminal activity may not be tracked.</p>}
        {evaluation.coverage_reasons?.includes('recording_incomplete') && <p className="text-xs text-ide-textMuted">Some activity could not be recorded.</p>}
      </>}
      </details>
      {unsavedChanges && <p className="text-xs text-ide-textMuted">Save your changes to include them in the assessment.</p>}
      {evaluationError && <p role="status" className="text-xs text-ide-textMuted">Evaluation unavailable; retrying.</p>}
    </section>
    <div className="p-3 border-b border-ide-border space-y-2">
      <div className="flex justify-between items-center"><h2 className="font-semibold">Coding agent</h2>
        <button type="button" disabled={busy} onClick={newChat} className="text-sm text-ide-accent disabled:opacity-50">+ New chat</button>
      </div>
      <select aria-label="Select chat" value={selected} disabled={busy} onChange={event => selectChat(event.target.value)}
        className="w-full p-1 bg-ide-bg border border-ide-border rounded text-sm disabled:opacity-50">
        {chats.map(chat => <option key={chat.id} value={chat.id}>{chat.title}</option>)}
      </select>
      {listError && <p role="alert" className="text-sm text-red-400">Could not load chats: {listError}. Reload to retry.</p>}
    </div>
    {selected && <ChatConversation key={selected} token={token} attempt={attempt} chat={selected}
      canStart={canStart} onRunningChange={onRunningChange} onBusyChange={setBusy}
      onOtherRunning={selectChat}
      onFinish={async () => { await onFinish(); await refreshChats(); }} />}
  </aside>;
}

function ChatConversation({ token, attempt, chat, canStart, onRunningChange, onBusyChange, onOtherRunning, onFinish }) {
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [prompt, setPrompt] = useState('');
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [turn, setTurn] = useState('');
  const cursor = useRef(0);
  const completed = useRef(false);
  const starting = useRef(false);
  const watching = useRef(false);
  const historyLost = useRef(false);
  const [pending, setPending] = useState(null);
  const [approval, setApproval] = useState(null);
  const [approving, setApproving] = useState(false);
  const pendingKey = `agent-request-${attempt}-${chat}`;
  const recoveredRequest = useRef('');

  async function watch(turnId) {
    if (watching.current) return;
    watching.current = true;
    setError('');
    try {
      if (!completed.current) {
        await streamTurn(token, attempt, turnId, cursor.current, event => {
          if (event.id) cursor.current = event.id;
          if (event.type === 'error' && event.message === 'Chat history could not be saved.') historyLost.current = true;
          if (event.type === 'approval_required') setApproval(event);
          if (event.type === 'approval_resolved') setApproval(null);
          setMessages(items => appendTimelineEvent(items, turnId, event));
          if (event.type === 'turn_finished') completed.current = true;
        }, chat);
      }
      await onFinish();
      const history = await createWorkspaceApi(token).chatHistory(attempt, chat);
      if (historyLost.current) setError('Some activity could not be saved. Copy anything you need before switching chats or reloading.');
      else setMessages(history.messages);
      setRunning(false);
      setTurn('');
      onRunningChange(false);
      onBusyChange(false);
    } catch (problem) {
      setError(problem.message || 'Connection lost. Reconnect to check the running turn.');
    } finally {
      watching.current = false;
    }
  }

  useEffect(() => {
    let cancelled = false;
    const saved = sessionStorage.getItem(pendingKey);
    if (saved) {
      try {
        const request = JSON.parse(saved);
        // Older versions stored the prompt; retain only the request ID.
        recoveredRequest.current = request.id || '';
        sessionStorage.setItem(pendingKey, JSON.stringify({ id: recoveredRequest.current }));
      } catch {
        sessionStorage.removeItem(pendingKey);
      }
    }
    createWorkspaceApi(token).chatHistory(attempt, chat).then(history => {
      if (cancelled) return;
      setLoading(false);
      setMessages(history.messages);
      setApproval(history.pending_approval || null);
      if (history.workspace_busy && history.active_chat && history.active_chat !== chat) {
        onRunningChange(true);
        onOtherRunning(history.active_chat);
        return;
      }
      if (history.running_turn) {
        sessionStorage.removeItem(pendingKey);
        recoveredRequest.current = '';
        setRunning(true);
        onRunningChange(true);
        setTurn(history.running_turn);
        watch(history.running_turn);
      } else if (history.workspace_busy) {
        onRunningChange(true);
        setError('Another session is using this workspace. Reload after it finishes.');
      } else {
        onRunningChange(false);
        onBusyChange(false);
        if (recoveredRequest.current) setError('Re-enter the same prompt to safely retry the previous request.');
      }
    }).catch(problem => { if (!cancelled) setError(`Could not check the agent state: ${problem.message}. Reload to retry.`); });
    return () => { cancelled = true; };
  }, [attempt, token, chat]);

  async function submitRequest(request) {
    if (starting.current) return;
    starting.current = true;
    setRunning(true);
    onRunningChange(true);
    onBusyChange(true);
    setError('');
    cursor.current = 0;
    completed.current = false;
    let accepted = false;
    try {
      const api = createWorkspaceApi(token);
      const result = await api.startChatTurn(attempt, chat, request.prompt, request.id);
      accepted = true;
      setPrompt('');
      const history = await api.chatHistory(attempt, chat);
      sessionStorage.removeItem(pendingKey);
      recoveredRequest.current = '';
      setPending(null);
      if (historyLost.current) setMessages(items => [...items, { role: 'user', content: request.prompt }]);
      else setMessages(history.messages);
      if (history.workspace_busy && history.active_chat && history.active_chat !== chat) {
        onOtherRunning(history.active_chat);
      } else if (history.running_turn || result.status === 'running') {
        const activeTurn = history.running_turn || result.turn_id;
        setTurn(activeTurn);
        await watch(activeTurn);
      } else if (history.workspace_busy) {
        setError('Another session is using this workspace. Reload after it finishes.');
      } else {
        await onFinish();
        setRunning(false);
        onRunningChange(false);
        onBusyChange(false);
        if (result.status === 'interrupted') setError('The earlier request was interrupted. Check the workspace before sending again.');
      }
    } catch (problem) {
      if (!accepted && problem.status && (problem.status < 500 || problem.status === 503)) {
        sessionStorage.removeItem(pendingKey);
        recoveredRequest.current = '';
        setPending(null);
        setPrompt(request.prompt);
        try {
          const history = await createWorkspaceApi(token).chatHistory(attempt, chat);
          if (history.active_chat && history.active_chat !== chat) {
            onOtherRunning(history.active_chat);
          } else if (history.running_turn) {
            setTurn(history.running_turn);
            setError(problem.message);
          } else if (history.workspace_busy) {
            setError('Another session is using this workspace. Reload after it finishes.');
          } else {
            setRunning(false);
            onRunningChange(false);
            onBusyChange(false);
            setError(problem.message);
          }
        } catch {
          setError('Could not confirm the workspace status. Reload after the API is available.');
        }
      } else {
        sessionStorage.setItem(pendingKey, JSON.stringify({ id: request.id }));
        setPending(request);
        setError('Could not confirm the request. Retry with the same request ID.');
      }
    } finally {
      starting.current = false;
    }
  }

  function send(event) {
    event.preventDefault();
    const text = prompt.trim();
    if (!text || starting.current || running || loading) return;
    const reason = canStart();
    if (reason) { setError(reason); return; }
    const request = { id: recoveredRequest.current || crypto.randomUUID(), prompt: text };
    sessionStorage.setItem(pendingKey, JSON.stringify({ id: request.id }));
    setPending(request);
    submitRequest(request);
  }

  async function decideApproval(approved) {
    if (!approval || !turn || approving) return;
    setApproving(true);
    try {
      await createWorkspaceApi(token).decideApproval(attempt, chat, turn, approval.call_id, approval.approval_id, approved);
      setApproval(null);
    } catch (problem) {
      setError(problem.message || 'Could not record the approval decision.');
    } finally {
      setApproving(false);
    }
  }

  const timeline = groupActivity(messages);
  const lastActivity = timeline.reduce((last, message, index) => message.role === 'activity' ? index : last, -1);

  return (
    <>
      <div className="agent-conversation flex-1 overflow-auto" aria-live="polite">
        {timeline.map((message, index) => message.role === 'activity' ? <details key={index} className="agent-activity">
          <summary><span>{running && index === lastActivity ? 'Working' : 'View activity'} <span aria-hidden="true">›</span><small className="agent-activity-latest">{message.events[message.events.length - 1]}</small></span><small>{message.events.length} events</small></summary>
          <ol>{message.events.map((event, eventIndex) => <li key={eventIndex}>{event}</li>)}</ol>
        </details> : message.role === 'files_changed' ? <div key={index} className="agent-files text-sm border border-ide-border rounded p-3 space-y-2">
          <strong>Changes during this turn</strong>
          {message.error && <p>{message.error}</p>}
          {message.files?.map(file => <details key={file.path}>
            <summary className="cursor-pointer">{file.path} <span className="text-green-400">+{file.added}</span> <span className="text-red-400">-{file.removed}</span></summary>
            <pre className="whitespace-pre-wrap break-all mt-2">{file.diff}</pre>
          </details>)}
        </div> : <div key={index} className={`agent-message agent-message--${message.role}`}>
          {message.role === 'user' ? message.content : <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content || ''}</ReactMarkdown>}
        </div>)}
        {approval && <div className="agent-approval text-sm border border-ide-border rounded p-3 space-y-2">
          <strong>Agent requests approval</strong>
          <p>{approval.reason}</p>
          {approval.kind !== 'continuation' && <><p>Tool: {approval.name}</p>
          <pre className="whitespace-pre-wrap break-all">{JSON.stringify(approval.args, null, 2)}</pre></>}
          <div className="flex gap-2">
            <button type="button" disabled={approving} onClick={() => decideApproval(true)}>{approval.kind === 'continuation' ? 'Continue' : 'Approve'}</button>
            <button type="button" disabled={approving} onClick={() => decideApproval(false)}>{approval.kind === 'continuation' ? 'Stop' : 'Reject'}</button>
          </div>
        </div>}
        {running && <p className="text-xs text-ide-textMuted">Agent turn in progress. Closing this page does not stop it.</p>}
        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {pending && error && <button className="underline text-sm" onClick={() => submitRequest(pending)}>Retry request</button>}
        {running && turn && error && <button className="underline text-sm" onClick={() => watch(turn)}>Reconnect to progress</button>}
      </div>
      <form onSubmit={send} className="agent-composer p-3 border-t border-ide-border space-y-2">
        <textarea aria-label="Agent prompt" value={prompt} onChange={event => setPrompt(event.target.value)}
          className="w-full p-2 bg-ide-bg border border-ide-border rounded text-sm" placeholder="Ask the agent about this project..." />
        <button disabled={loading || running || !prompt.trim()} className="px-3 py-1 rounded bg-ide-accent text-ide-bg disabled:opacity-50">Send</button>
      </form>
    </>
  );
}
