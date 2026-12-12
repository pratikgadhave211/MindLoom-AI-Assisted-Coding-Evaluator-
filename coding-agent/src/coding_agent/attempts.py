import threading
import hashlib
import hmac
from collections import deque
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace
import psycopg
from psycopg.rows import dict_row
from langchain_core.messages import AIMessage, HumanMessage

from .agent import run_turn
from .config import load_config
from .container_workspace import start_workspace, stop_workspace, resume_workspace, run_workspace_tool, docker
from .memory import open_memory, get_workspace, get_challenge, save_workspace, ensure_original_chat, append_chat_event, record_evidence, get_evidence
from .runtime.sanity import check_prompt
from .safety.privacy import protect_prompt
from .safety.pii_analyzer import analyze_user_prompt
from .safety.secret_store import SecretStore
from .runtime.tracing import record_privacy_scan
from .runtime.diagnostics import log_error
from .evaluation.direction import run_direction_check, run_latest_direction_check, load_challenge, load_code_context, latest_direction, latest_code
from .evaluation.predictometer import combine_signals
from .evaluation.predictometer_rules import evaluate_rules
from .evaluation.submission_snapshot import create_snapshot, snapshot_name
from .evaluation.submission_tests import cleanup_submission
from .evaluation.evidence_state import capture_checkpoints, make_manifest
from psycopg.types.json import Jsonb


def challenge_problem(challenge_id):
    if challenge_id == 'flaskr-secure-search':
        question = Path(__file__).resolve().parents[2] / 'challenges/flaskr-secure-search/question.md'
        return question.read_text(encoding='utf-8')
    return load_challenge()['problem']


class Turn:
    def __init__(self, chat_id=None, save=None):
        self.events = deque(maxlen=200)
        self.condition = threading.Condition()
        self.done = False
        self.next_id = 1
        self.chat_id = chat_id
        self.save = save
        self.status = 'running'
        self.pending_approval = None
        self.approval_decision = None

    def request_approval(self, request):
        """Publish an approval request and wait for a single matching decision."""
        with self.condition:
            self.pending_approval = {**request, 'approval_id': str(uuid4())}
            self.approval_decision = None
            self.publish({'type': 'approval_required', **self.pending_approval})
            self.condition.wait_for(lambda: self.approval_decision is not None, timeout=300)
            approved = self.approval_decision is True
            self.pending_approval = None
            self.approval_decision = None
            self.publish({'type': 'approval_resolved', 'call_id': request['call_id'], 'approved': approved})
            return {'call_id': request['call_id'], 'approved': approved}

    def decide_approval(self, call_id, approval_id, approved):
        """Accept exactly one decision for the currently pending call."""
        with self.condition:
            if (not self.pending_approval or self.pending_approval['call_id'] != call_id
                    or self.pending_approval['approval_id'] != approval_id or self.approval_decision is not None):
                raise ValueError('Approval is no longer pending or does not match.')
            self.approval_decision = approved
            self.condition.notify_all()

    def publish(self, event):
        with self.condition:
            event = dict(event, id=self.next_id)
            self.next_id += 1
            save_failed = False
            if self.save:
                try:
                    self.save(event)
                except Exception as error:
                    log_error('chat history error', error)
                    self.save = None
                    save_failed = True
            self.events.append(event)
            if save_failed:
                self.events.append({'id': self.next_id, 'type': 'error',
                                    'message': 'Chat history could not be saved.'})
                self.next_id += 1
            self.condition.notify_all()


class AttemptManager:
    def __init__(self):
        self.attempts = {}
        self.lock = threading.Lock()

    def create(self, challenge_id='flaskr-post-authorization', user_id=None):
        if challenge_id not in ('flaskr-post-authorization', 'flaskr-secure-search'):
            raise ValueError('Unknown challenge.')
        return self._open(str(uuid4()), resume=False, challenge_id=challenge_id, user_id=user_id)

    def resume(self, attempt_id):
        return self._open(attempt_id, resume=True)

    def _chat_memory(self, attempt):
        if 'chat_memory' not in attempt:
            conn = psycopg.connect(attempt['config'].checkpoint_database_url, autocommit=True, row_factory=dict_row)
            attempt['chat_memory'] = SimpleNamespace(conn=conn)
        return attempt['chat_memory']

    def _open(self, attempt_id, resume, challenge_id=None, user_id=None):
        with self.lock:
            if attempt_id in self.attempts:
                raise ValueError("Attempt is already open.")
            config = load_config()
            if not config.checkpoint_database_url:
                raise ValueError("Checkpoint database is not configured.")
            memory_context = open_memory(config.checkpoint_database_url, attempt_id)
            memory = memory_context.__enter__()
            workspace = None
            initial_snapshot = None
            try:
                volume = get_workspace(memory, attempt_id) if resume else None
                if resume and not volume:
                    raise KeyError(attempt_id)
                if resume:
                    challenge_id = get_challenge(memory, attempt_id) or 'flaskr-post-authorization'
                    interrupted = memory.conn.execute("SELECT id, status, snapshot FROM submissions WHERE attempt_id = %s AND queue_generation IS NULL AND status IN ('preparing', 'running', 'testing', 'reviewing')", (attempt_id,)).fetchall()
                    for row in interrupted:
                        cleanup_submission(row['id'])
                        if row['status'] == 'preparing' and row['snapshot'] == snapshot_name(row['id']):
                            volumes = docker('volume', 'ls', '--format', '{{.Name}}').stdout.splitlines()
                            if row['snapshot'] in volumes:
                                docker('volume', 'rm', row['snapshot'])
                folder = 'flaskr-secure-search' if challenge_id == 'flaskr-secure-search' else 'broken-flaskr-blog'
                template = Path(__file__).resolve().parents[3] / 'broken-repos' / folder
                workspace = resume_workspace(volume) if resume else start_workspace(template)
                problem = None
                if not resume:
                    # Snapshot before the user or agent can change the new workspace.
                    initial_snapshot = create_snapshot(workspace, attempt_id)
                    problem = challenge_problem(challenge_id)
                    save_workspace(memory, attempt_id, workspace.volume, challenge_id, user_id, initial_snapshot, problem)
                else:
                    problem = memory.conn.execute('SELECT challenge_problem FROM agent_workspaces WHERE thread_id = %s', (attempt_id,)).fetchone()['challenge_problem']
                chats_enabled = bool(memory.conn.execute('SELECT id FROM agent_chats WHERE id = %s',
                                                          (attempt_id,)).fetchone()) if resume else False
                if resume:
                    memory.conn.execute("UPDATE agent_requests SET status = 'interrupted' WHERE attempt_id = %s AND status = 'running'", (attempt_id,))
                    memory.conn.execute("UPDATE submissions SET status = 'interrupted' WHERE attempt_id = %s AND queue_generation IS NULL AND status IN ('preparing', 'running', 'testing', 'reviewing')", (attempt_id,))
                self.attempts[attempt_id] = {"workspace": workspace, "memory": memory,
                    "memory_context": memory_context, "config": config, "busy": False, "turns": {},
                    "chats_enabled": chats_enabled, "challenge_id": challenge_id, "problem": problem}
            except BaseException:
                if initial_snapshot:
                    try:
                        docker('volume', 'rm', initial_snapshot)
                    except Exception:
                        pass
                if workspace is not None:
                    stop_workspace(workspace)
                memory_context.__exit__(None, None, None)
                raise
        return attempt_id

    def start_turn(self, attempt_id, prompt, chat_id=None, request_id=None):
        prompt = check_prompt(prompt)
        with self.lock:
            attempt = self.attempts[attempt_id]
        # Scanning can take time; do not hold the manager lock for other users.
        secrets_for_turn = SecretStore()
        try:
            protected_prompt, masked_count = protect_prompt(prompt, detector=analyze_user_prompt, secret_store=secrets_for_turn)
        except RuntimeError:
            record_privacy_scan(attempt["config"], 0, "failed")
            raise
        with self.lock:
            if self.attempts.get(attempt_id) is not attempt:
                raise KeyError(attempt_id)
            fingerprint = None
            if request_id:
                key = getattr(attempt["config"], "fingerprint_key", "")
                if not key:
                    raise RuntimeError("Privacy protection requires AGENT_API_TOKEN.")
                # A keyed digest identifies retries without storing the original prompt.
                message = f"mindloom-prompt:{attempt_id}:{chat_id}:{prompt}"
                fingerprint = hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()
                self._check_chat(attempt, attempt_id, chat_id)
                chat_memory = self._chat_memory(attempt)
                existing = chat_memory.conn.execute(
                    'SELECT attempt_id, chat_id, prompt, prompt_fingerprint, turn_id, status FROM agent_requests WHERE request_id = %s',
                    (request_id,)).fetchone()
                if existing:
                    same_prompt = (hmac.compare_digest(existing['prompt_fingerprint'], fingerprint)
                                   if existing['prompt_fingerprint'] else existing['prompt'] == prompt)
                    if existing['attempt_id'] != attempt_id or existing['chat_id'] != chat_id or not same_prompt:
                        raise ValueError('Request ID was already used for another request.')
                    turn = attempt['turns'].get(existing['turn_id'])
                    status = turn.status if turn and turn.done else existing['status']
                    return existing['turn_id'], status
            if attempt["busy"]:
                raise ValueError("An agent turn is already running.")
            if attempt.get('terminal_open'):
                raise ValueError('Disconnect the terminal before starting the agent.')
            if not attempt["workspace"].active:
                raise ValueError("The workspace is stopped.")
            # Legacy API turns become part of the original chat once chats exist.
            if chat_id is None and attempt.get('chats_enabled'):
                chat_id = attempt_id
            if chat_id:
                self._check_chat(attempt, attempt_id, chat_id)
            # Protect the prompt before chat history, traces, Jev, or the model see it.
            prompt = protected_prompt
            attempt["busy"] = True
            turn_id = str(uuid4())
            try:
                chat_memory = self._chat_memory(attempt)
                with chat_memory.conn.transaction():
                    if chat_id:
                        if request_id:
                            row = chat_memory.conn.execute(
                                "INSERT INTO agent_requests (request_id, attempt_id, chat_id, prompt, turn_id, status, prompt_fingerprint) VALUES (%s, %s, %s, %s, %s, 'running', %s) ON CONFLICT DO NOTHING RETURNING request_id",
                                (request_id, attempt_id, chat_id, prompt, turn_id, fingerprint)).fetchone()
                            if not row:
                                raise ValueError('Request ID was already used for another request.')
                        append_chat_event(chat_memory, chat_id, turn_id, {'type': 'prompt', 'message': prompt})
                        chat_memory.conn.execute("UPDATE agent_chats SET title = %s WHERE id = %s AND title = 'New chat'",
                                                       (prompt[:60], chat_id))
                    record_evidence(chat_memory, attempt_id, f'prompt:{turn_id}',
                                    {'type': 'prompt_accepted', 'source': 'user', 'turn_id': turn_id, 'chat_id': chat_id})
            except Exception:
                attempt['busy'] = False
                raise
            def save_event(event):
                if chat_id:
                    try:
                        append_chat_event(chat_memory, chat_id, turn_id, event)
                    except Exception:
                        attempt['evidence_incomplete'] = True
                        raise
                if event['type'] in ('tool_started', 'tool_finished', 'tool_limit_reached', 'model_call'):
                    evidence = {key: event[key] for key in ('type', 'name', 'path', 'status', 'call_id', 'limit', 'usage', 'model', 'provider', 'result_truncated') if key in event}
                    evidence.update({'source': 'agent', 'turn_id': turn_id, 'chat_id': chat_id})
                    if event.get('type') == 'tool_started' and event.get('name') == 'run_command':
                        evidence['changes_tracked'] = False
                    try:
                        record_evidence(chat_memory, attempt_id, f'turn:{turn_id}:{event["id"]}', evidence)
                    except Exception as error:
                        attempt['evidence_incomplete'] = True
                        log_error('predictometer evidence error', error)
            save = save_event
            turn = Turn(chat_id, save)
            attempt["turns"][turn_id] = turn

        def worker():
            from .turn_diff import capture_workspace, compare_files
            before = None
            try:
                before = capture_workspace(attempt['workspace'])
            except Exception as error:
                log_error('turn diff capture error', error)
            attempt["workspace"].secret_store = secrets_for_turn
            attempt["workspace"].approval_handler = turn.request_approval
            turn.publish({"type": "turn_started"})
            record_privacy_scan(attempt["config"], masked_count, "completed")
            if masked_count:
                turn.publish({"type": "progress_update", "message": "Sensitive information was replaced before sending to the agent."})
            status = "failed"
            try:
                result = run_turn(prompt, attempt["workspace"], attempt["memory"], chat_id or attempt_id,
                                  attempt["config"], turn.publish)
                if result.get("error"):
                    turn.publish({"type": "error", "message": result["error"]})
                    if result.get("stopped"):
                        status = "stopped"
                else:
                    turn.publish({"type": "answer", "message": result.get("answer", "")})
                    status = "completed"
            except Exception as error:
                log_error('turn error', error)
                turn.publish({"type": "error", "message": "The agent turn failed. Check the server logs and workspace."})
            finally:
                try:
                    if before is None:
                        raise ValueError('Before state unavailable')
                    changes = compare_files(before, capture_workspace(attempt['workspace']))
                    if sum(len(item['diff'].encode('utf-8')) for item in changes) > 200000:
                        raise ValueError('Turn diff exceeds size limit')
                    if changes:
                        turn.publish({'type': 'files_changed', 'files': changes})
                except Exception as error:
                    log_error('turn diff error', error)
                    turn.publish({'type': 'files_changed', 'files': [], 'error': 'Changes during this turn could not be calculated.'})
                secrets_for_turn.clear()
                attempt["workspace"].secret_store = None
                attempt["workspace"].approval_handler = None
                turn.publish({"type": "turn_finished", "status": status})
                turn.status = status if turn.save or not chat_id else 'interrupted'
                if request_id:
                    try:
                        chat_memory.conn.execute('UPDATE agent_requests SET status = %s WHERE request_id = %s',
                                                 (turn.status, request_id))
                    except Exception as error:
                        log_error('request status error', error)
                        turn.status = 'interrupted'
                        turn.publish({'type': 'error', 'message': 'Could not save the request status. Check the workspace before retrying.'})
                with self.lock:
                    attempt["busy"] = False
                    # Assess only after a completed turn has finished changing files.
                    if turn.status == 'completed' and getattr(attempt['config'], 'jev_api_key', ''):
                        extra = (attempt['challenge_id'],) if attempt.get('challenge_id', 'flaskr-post-authorization') != 'flaskr-post-authorization' else ()
                        self._start_assessment(attempt_id, attempt, run_direction_check,
                            (attempt['config'].checkpoint_database_url, attempt_id, turn_id,
                             prompt, attempt['config'].jev_api_key, attempt['workspace']) + extra)
                with turn.condition:
                    turn.done = True
                    turn.condition.notify_all()

        thread = threading.Thread(target=worker, daemon=True)
        with self.lock:
            attempt["thread"] = thread
            try:
                thread.start()
            except Exception:
                attempt['busy'] = False
                if request_id:
                    chat_memory.conn.execute("UPDATE agent_requests SET status = 'interrupted' WHERE request_id = %s", (request_id,))
                raise
        return (turn_id, 'running') if request_id else turn_id

    def events(self, attempt_id, turn_id, after, timeout=1, chat_id=None):
        with self.lock:
            turn = self.attempts[attempt_id]["turns"][turn_id]
            if chat_id is not None and turn.chat_id != chat_id:
                raise KeyError(chat_id)
        with turn.condition:
            if not turn.done and not any(event["id"] > after for event in turn.events):
                turn.condition.wait(timeout)
            if turn.events and after < turn.events[0]["id"] - 1:
                raise ValueError("Some earlier events are no longer available.")
            return [event for event in turn.events if event["id"] > after], turn.done

    def _check_chat(self, attempt, attempt_id, chat_id):
        row = self._chat_memory(attempt).conn.execute('SELECT id FROM agent_chats WHERE id = %s AND attempt_id = %s',
                                             (chat_id, attempt_id)).fetchone()
        if not row:
            raise KeyError(chat_id)

    def list_chats(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            if attempt['busy'] and not attempt.get('chats_enabled'):
                raise ValueError('Wait for the current turn to finish before opening chats.')
            chat_memory = self._chat_memory(attempt)
            ensure_original_chat(attempt['memory'], attempt_id, chat_memory)
            attempt['chats_enabled'] = True
            return list(chat_memory.conn.execute(
                'SELECT id, title FROM agent_chats WHERE attempt_id = %s ORDER BY created_at, id',
                (attempt_id,)).fetchall())

    def create_chat(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            if attempt['busy']:
                raise ValueError('Wait for the agent to finish before starting a new chat.')
            chat_memory = self._chat_memory(attempt)
            ensure_original_chat(attempt['memory'], attempt_id, chat_memory)
            attempt['chats_enabled'] = True
            chat_id = str(uuid4())
            chat_memory.conn.execute('INSERT INTO agent_chats (id, attempt_id) VALUES (%s, %s)',
                                           (chat_id, attempt_id))
            return {'id': chat_id, 'title': 'New chat'}

    def chat_history(self, attempt_id, chat_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            self._check_chat(attempt, attempt_id, chat_id)
            rows = self._chat_memory(attempt).conn.execute(
                'SELECT turn_id, event FROM agent_chat_events WHERE chat_id = %s ORDER BY id', (chat_id,)).fetchall()
            running = None
            active_chat = None
            if attempt['busy']:
                turn_id = next(reversed(attempt['turns']))
                active_chat = attempt['turns'][turn_id].chat_id
                if active_chat == chat_id:
                    running = turn_id
            messages = []
            started = set()
            finished = set()
            for row in rows:
                event = row['event']
                if event['type'] == 'turn_started':
                    started.add(row['turn_id'])
                elif event['type'] == 'turn_finished':
                    finished.add(row['turn_id'])
                message = None
                if event['type'] in ('prompt', 'answer', 'error', 'progress_update'):
                    role = {'prompt': 'user', 'answer': 'assistant', 'error': 'error', 'progress_update': 'progress'}[event['type']]
                    message = {'role': role, 'content': event.get('message', '')}
                elif event['type'] == 'tool_started':
                    message = {'role': 'tool', 'content': f"{event.get('name', 'tool')} requested"}
                elif event['type'] == 'tool_finished':
                    message = {'role': 'tool', 'content': f"{event.get('name', 'tool')}: {event.get('status', 'recorded')}"}
                elif event['type'] == 'files_changed':
                    message = {'role': 'files_changed', 'files': event.get('files', []), 'error': event.get('error')}
                if message:
                    if event.get('id') is not None:
                        message['event_key'] = f"{row['turn_id']}:{event['id']}"
                    messages.append(message)
            if started - finished - {running}:
                messages.append({'role': 'error', 'content': 'An earlier turn was interrupted before it finished.'})
            turn = attempt['turns'].get(running) if running else None
            return {'messages': messages, 'running_turn': running, 'active_chat': active_chat,
                    'workspace_busy': attempt['busy'], 'pending_approval': turn.pending_approval if turn else None}

    def decide_approval(self, attempt_id, chat_id, turn_id, call_id, approval_id, approved):
        """Apply a decision only to the specified active attempt, chat and turn."""
        with self.lock:
            attempt = self.attempts[attempt_id]
            turn = attempt['turns'].get(turn_id)
            if not turn or turn.done or turn.chat_id != chat_id:
                raise ValueError('Approval is no longer pending or does not match.')
            turn.decide_approval(call_id, approval_id, approved)

    def history(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            if attempt["busy"]:
                return {"messages": [], "running_turn": next(reversed(attempt["turns"]))}
            checkpoint = attempt["memory"].get_tuple({"configurable": {"thread_id": attempt_id}})
            messages = []
            if checkpoint:
                for item in checkpoint.checkpoint.get("channel_values", {}).get("messages", []):
                    if isinstance(item, HumanMessage) and isinstance(item.content, str):
                        messages.append({"role": "user", "content": item.content})
                    elif isinstance(item, AIMessage) and not item.tool_calls and not item.invalid_tool_calls and item.text:
                        messages.append({"role": "assistant", "content": item.text})
            return {"messages": messages, "running_turn": None}

    def file(self, attempt_id, name, args):
        # One local lock keeps API saves from overlapping an agent turn.
        with self.lock:
            attempt = self.attempts[attempt_id]
            if name == "write_editor_file" and attempt["busy"]:
                raise ValueError("Cannot save while the agent is working.")
            if name == 'write_editor_file' and attempt.get('terminal_open'):
                raise ValueError('Disconnect the terminal before saving a file.')
            if not attempt["workspace"].active:
                raise ValueError("The workspace is stopped.")
            result = run_workspace_tool(attempt["workspace"], name, args)
            if name == 'write_editor_file' and result.get('status') == 'completed':
                try:
                    record_evidence(self._chat_memory(attempt), attempt_id, f'file:{uuid4()}',
                                    {'type': 'file_saved', 'source': 'user', 'path': args.get('path', '')})
                except Exception as error:
                    attempt['evidence_incomplete'] = True
                    log_error('predictometer evidence error', error)
                self._refresh_predictometer(attempt_id, attempt)
            return result

    def _start_assessment(self, attempt_id, attempt, target, args):
        generation = attempt.get('assessment_generation', 0) + 1
        attempt['assessment_generation'] = generation
        attempt['assessment_running'] = True

        def assess():
            try:
                target(*args)
            finally:
                with self.lock:
                    if self.attempts.get(attempt_id) is attempt and attempt.get('assessment_generation') == generation:
                        attempt['assessment_running'] = False
        try:
            threading.Thread(target=assess, daemon=True).start()
        except RuntimeError as error:
            attempt['assessment_running'] = False
            log_error('predictometer refresh error', error)

    def _refresh_predictometer(self, attempt_id, attempt):
        config = attempt.get('config')
        if getattr(config, 'jev_api_key', ''):
            extra = (attempt['challenge_id'],) if attempt.get('challenge_id', 'flaskr-post-authorization') != 'flaskr-post-authorization' else ()
            self._start_assessment(attempt_id, attempt, run_latest_direction_check,
                                   (config.checkpoint_database_url, attempt_id, config.jev_api_key, attempt['workspace']) + extra)

    def evidence(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            result = get_evidence(self._chat_memory(attempt), attempt_id)
            result['incomplete'] = bool(attempt.get('evidence_incomplete')) or any(
                row['event'].get('changes_tracked') is False for row in result['events'])
            return result

    def question(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            challenge_id = attempt.get('challenge_id', 'flaskr-post-authorization')
            if challenge_id == 'flaskr-secure-search':
                return {'challenge_id': challenge_id, 'title': 'Secure, searchable blog posts',
                        'question': attempt.get('problem') or challenge_problem(challenge_id)}
            return {'challenge_id': challenge_id, 'title': 'Blog post authorization',
                    'question': attempt.get('problem') or challenge_problem(challenge_id)}

    def submit(self, attempt_id, request_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            connection = self._chat_memory(attempt).conn
            previous = connection.execute('SELECT id, status FROM submissions WHERE attempt_id = %s AND request_id = %s',
                                          (attempt_id, request_id)).fetchone()
            if previous:
                return {'submission_id': previous['id'], 'status': previous['status']}
            if attempt.get('challenge_id') != 'flaskr-secure-search':
                raise ValueError('Start the secure search challenge before submitting.')
            if attempt.get('busy') or attempt.get('terminal_open') or attempt.get('submission_running'):
                raise ValueError('Wait for the agent, terminal and previous submission to finish.')
            active = connection.execute("SELECT id FROM submissions WHERE attempt_id = %s AND status IN ('queued', 'retrying', 'testing', 'reviewing')", (attempt_id,)).fetchone()
            if active:
                raise ValueError('Wait for the previous submission to finish.')
            if not attempt['workspace'].active:
                raise ValueError('The workspace is stopped.')
            submission_id = str(uuid4())
            snapshot = snapshot_name(submission_id)
            connection.execute("INSERT INTO submissions (id, attempt_id, request_id, snapshot, status) VALUES (%s, %s, %s, %s, 'preparing')",
                               (submission_id, attempt_id, request_id, snapshot))
            try:
                create_snapshot(attempt['workspace'], submission_id)
                revision = connection.execute('SELECT COALESCE(MAX(id), 0) AS revision FROM predictometer_events WHERE attempt_id = %s',
                                              (attempt_id,)).fetchone()['revision']
                chat_revision = connection.execute('''SELECT COALESCE(MAX(e.id), 0) AS revision FROM agent_chat_events e
                    JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s''', (attempt_id,)).fetchone()['revision']
                chats = connection.execute('SELECT id FROM agent_chats WHERE attempt_id = %s ORDER BY id', (attempt_id,)).fetchall()
                chat_ids = [row['id'] for row in chats] or [attempt_id]
                checkpoints = capture_checkpoints(attempt['memory'], chat_ids)
                workspace_row = connection.execute('SELECT initial_snapshot, challenge_problem FROM agent_workspaces WHERE thread_id = %s', (attempt_id,)).fetchone()
                initial_snapshot = workspace_row['initial_snapshot'] if workspace_row else None
                problem = workspace_row['challenge_problem'] if workspace_row else None
                manifest = make_manifest(attempt_id, attempt['challenge_id'], snapshot, revision, chat_revision, checkpoints, initial_snapshot, problem)
                with connection.transaction():
                    connection.execute("""UPDATE submissions SET status = 'queued', queue_generation = 0,
                        queued_at = now(), evidence_revision = %s, chat_revision = %s, evidence_incomplete = %s,
                        evidence_manifest = %s WHERE id = %s""", (revision, chat_revision,
                        bool(attempt.get('evidence_incomplete')), Jsonb(manifest), submission_id))
                    connection.execute('INSERT INTO evaluation_outbox (submission_id, generation, priority) VALUES (%s, 0, 0)', (submission_id,))
            except Exception:
                try:
                    docker('volume', 'rm', snapshot)
                except Exception:
                    pass
                connection.execute("UPDATE submissions SET status = 'failed' WHERE id = %s", (submission_id,))
                raise
            return {'submission_id': submission_id, 'status': 'queued'}

    def submission(self, attempt_id, submission_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            row = self._chat_memory(attempt).conn.execute(
                'SELECT id, status, report FROM submissions WHERE id = %s AND attempt_id = %s',
                (submission_id, attempt_id)).fetchone()
            if not row:
                raise KeyError(submission_id)
            return {'submission_id': row['id'], 'status': row['status'], 'report': row['report']}

    def predictometer(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            evidence = get_evidence(self._chat_memory(attempt), attempt_id)
            rows = evidence['events']
            revision = evidence['revision']
            challenge_id = attempt.get('challenge_id', 'flaskr-post-authorization')
            challenge = load_challenge() if challenge_id == 'flaskr-post-authorization' else load_challenge(challenge_id)
            incomplete = bool(attempt.get('evidence_incomplete')) or any(
                row['event'].get('changes_tracked') is False for row in rows)
            reasons = []
            if any(row['event'].get('type') == 'tool_started' and row['event'].get('name') == 'run_command' for row in rows):
                reasons.append('command_activity')
            if any(row['event'].get('type') == 'terminal_opened' for row in rows):
                reasons.append('terminal_activity')
            if attempt.get('evidence_incomplete') or (incomplete and not reasons):
                reasons.append('recording_incomplete')
            direction = latest_direction(rows)
            comparison = latest_code(rows)
            rules = {'status': 'unavailable', 'score': None}
            assessing = attempt.get('busy') or attempt.get('assessment_running')
            if assessing or attempt.get('terminal_open'):
                comparison = {'status': 'pending', 'score': None}
                rules['status'] = 'pending'
            else:
                try:
                    context = load_code_context(challenge, attempt['workspace'])
                    if context is not None:
                        outcome = evaluate_rules(challenge, [row['event'] for row in rows],
                                                 context['original'], context['current'], incomplete)
                        rules = {'status': 'ready' if outcome['score'] is not None else 'unavailable',
                                 'score': outcome['score']}
                except Exception as error:
                    log_error('predictometer rules error', error)
            signals = {'direction': direction, 'comparison': comparison, 'rules': rules}
            for signal in signals.values():
                signal['revision'] = revision
            result = combine_signals(signals, revision)
            if assessing:
                result.update({'status': 'assessing', 'score': None})
            elif comparison['status'] != 'ready':
                result.update({'status': 'insufficient_evidence', 'score': None})
            result.update({'prompt_count': evidence['prompt_count'], 'prompt_limit': challenge['prompt_limit'],
                           'components': signals, 'coverage_incomplete': incomplete, 'coverage_reasons': reasons})
            return result

    def terminal_workspace(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            if not attempt['workspace'].active:
                raise ValueError('The workspace is stopped.')
            if attempt['busy']:
                raise ValueError('Wait for the agent to finish before opening the terminal.')
            if attempt.get('terminal_open'):
                raise ValueError('A terminal is already open for this attempt.')
            try:
                record_evidence(self._chat_memory(attempt), attempt_id, f'terminal:{uuid4()}',
                                {'type': 'terminal_opened', 'source': 'user', 'changes_tracked': False})
            except Exception as error:
                attempt['evidence_incomplete'] = True
                log_error('predictometer evidence error', error)
            attempt['terminal_open'] = True
            return attempt['workspace'].container

    def release_terminal(self, attempt_id):
        with self.lock:
            if attempt_id in self.attempts:
                attempt = self.attempts[attempt_id]
                try:
                    # Restart kills all terminal processes, including detached children.
                    docker('restart', attempt['workspace'].container)
                except Exception:
                    attempt['workspace'].active = False
                    raise
                finally:
                    attempt['terminal_open'] = False
                self._refresh_predictometer(attempt_id, attempt)

    def close(self, attempt_id):
        with self.lock:
            attempt = self.attempts[attempt_id]
            if attempt["busy"] or attempt.get('submission_running'):
                raise ValueError("An agent turn is still running.")
            stop_workspace(attempt["workspace"])
            if 'chat_memory' in attempt:
                attempt['chat_memory'].conn.close()
            attempt["memory_context"].__exit__(None, None, None)
            del self.attempts[attempt_id]
            return attempt["workspace"].volume

    def shutdown(self):
        # Stop this service's containers, keeping the workspace volumes.
        with self.lock:
            active = list(self.attempts.items())
        for attempt_id, attempt in active:
            thread = attempt.get("thread")
            if attempt["busy"]:
                try:
                    docker("kill", attempt["workspace"].container)
                    attempt["workspace"].active = False
                except Exception:
                    print("Could not stop an active agent container during shutdown.")
                if thread:
                    thread.join(timeout=35)
            if thread and thread.is_alive():
                print("An agent turn did not stop during shutdown; check Docker.")
                continue
            try:
                self.close(attempt_id)
            except Exception:
                print("Could not clean up an attempt during shutdown; check Docker.")
