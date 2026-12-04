"""Read protected evidence for one user-owned submission."""
import json
import re
from pathlib import PurePosixPath, PureWindowsPath

from ..database.connection import connect

PAGE_SIZE = 4


def checkpoint_tool_events(memory, reference, call_ids):
    """Select matching tool requests and results from the frozen checkpoint."""
    from .evidence_state import load_checkpoint
    events = load_checkpoint(memory, reference)
    if events is None:
        return {'status': 'unavailable', 'events': []}
    matches = []
    for event in events:
        if event['type'] == 'model_response':
            calls = [call for call in event['tool_calls'] if call.get('id') in call_ids]
            for call in calls:
                arguments = json.dumps(call.get('args', {}), ensure_ascii=False, default=str)
                matches.append({'type': 'tool_request', 'call_id': call['id'], 'name': call.get('name'),
                    'arguments_excerpt': arguments[:500], 'truncated': len(arguments) > 500, 'source': event['source']})
        elif event['type'] == 'tool_result' and event.get('tool_call_id') in call_ids:
            content = str(event['content'])
            matches.append({'type': 'tool_result', 'call_id': event['tool_call_id'],
                'content_excerpt': content[:500], 'truncated': len(content) > 500, 'source': event['source']})
    return {'status': 'available', 'events': matches[:8], 'truncated': len(matches) > 8}


def safe_path(path):
    """Accept only ordinary workspace-relative paths, never secret files."""
    if not isinstance(path, str) or not path or '\x00' in path or '\\' in path:
        raise ValueError('Use a relative workspace path.')
    posix = PurePosixPath(path)
    windows = PureWindowsPath(path)
    if posix.is_absolute() or windows.is_absolute() or windows.drive or '..' in posix.parts:
        raise ValueError('Use a relative workspace path.')
    if any(part.lower() in ('.git', '.ssh', '.aws') or part.lower() == '.env' or part.lower().startswith('.env.')
           or part.lower().endswith(('.pem', '.key', '.p12', '.pfx')) for part in posix.parts):
        raise ValueError('This path is not available for review.')
    return str(posix)


def test_summary(report):
    correctness = report.get('correctness') if isinstance(report, dict) else None
    if not isinstance(correctness, dict):
        return {'final_checks': {'status': 'unavailable'}}
    return {'final_checks': {key: correctness[key] for key in
            ('status', 'passed', 'total', 'behaviors', 'visible_tests') if key in correctness}}


def protect_result(value):
    """Mask detected private values before evidence is sent to a model."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    try:
        if len(text) > 24000:
            return {'status': 'unavailable', 'reason': 'Evidence exceeds the response limit; request a smaller section.'}
        from ..safety.pii_analyzer import analyze_prompt
        spans = analyze_prompt(text)
        # Merge overlapping detections so replacements do not expose partial secrets.
        merged = []
        for item in sorted(spans, key=lambda item: item['start']):
            start, end = item['start'], item['end']
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
                raise ValueError('Invalid privacy span')
            if merged and start < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        for start, end in reversed(merged):
            text = text[:start] + '[REDACTED]' + text[end:]
        return json.loads(text)
    except Exception:
        # Do not leak evidence when the privacy scanner or redaction fails.
        return {'status': 'unavailable', 'reason': 'Evidence privacy check could not complete.'}


class EvidenceReader:
    def __init__(self, database_url, user_id, submission_id):
        self.database_url = database_url
        self.user_id = user_id
        self.submission_id = submission_id

    def _submission(self, db):
        # Bind the submission to its owner on every operation.
        row = db.execute('''SELECT s.attempt_id, s.evidence_manifest, s.report, s.status
            FROM submissions s JOIN agent_workspaces w ON w.thread_id = s.attempt_id
            WHERE s.id = %s AND w.user_id = %s''', (self.submission_id, self.user_id)).fetchone()
        if not row or not isinstance(row['evidence_manifest'], dict):
            raise ValueError('Evidence is unavailable.')
        return row

    def _checkpoint_tools(self, reference, call_ids):
        """Read only tool calls linked to recorded events in the captured chat."""
        if not reference or not call_ids:
            return {'status': 'unavailable', 'events': []}
        from langgraph.checkpoint.postgres import PostgresSaver
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        try:
            with PostgresSaver.from_conn_string(self.database_url) as memory:
                memory.serde = JsonPlusSerializer(allowed_msgpack_modules=None)
                return checkpoint_tool_events(memory, reference, call_ids)
        except Exception:
            return {'status': 'unavailable', 'events': []}

    def overview(self, cursor=0, include_files=False, files_cursor=0):
        if type(cursor) is not int or cursor < 0 or type(include_files) is not bool or type(files_cursor) is not int or files_cursor < 0:
            raise ValueError('Invalid cursor.')
        with connect(self.database_url) as db:
            row = self._submission(db)
            manifest = row['evidence_manifest']
            turns = db.execute('''SELECT e.turn_id, MIN(e.id) AS first_id FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s AND e.id <= %s
                GROUP BY e.turn_id HAVING MIN(e.id) > %s ORDER BY first_id LIMIT 101''',
                (row['attempt_id'], manifest['chat_boundary'], cursor)).fetchall()
            result = {'challenge_id': manifest['challenge_id'], 'problem': manifest.get('problem'),
                      'workspace': {name: item.get('status', 'unavailable') for name, item in manifest['workspace'].items()},
                      'turn_ids': [item['turn_id'] for item in turns[:100]],
                      'next_cursor': turns[99]['first_id'] if len(turns) > 100 else None,
                      'checkpoints': [item.get('status', 'unavailable') for item in manifest.get('checkpoints', [])],
                      'submission_status': row['status']}
            submitted = manifest['workspace'].get('submitted', {}).get('reference')
        if include_files:
            from .snapshot_reader import list_snapshot_files
            from .submission_snapshot import snapshot_name
            if submitted != snapshot_name(self.submission_id):
                result['files'] = {'status': 'unavailable', 'reason': 'Invalid snapshot reference.'}
            else:
                result['files'] = list_snapshot_files(submitted, files_cursor)
        return protect_result(result)

    def turn(self, turn_id, cursor=0):
        if not isinstance(turn_id, str) or not turn_id or type(cursor) is not int or cursor < 0:
            raise ValueError('Invalid turn or cursor.')
        with connect(self.database_url) as db:
            row = self._submission(db)
            chat_count = db.execute('''SELECT COUNT(DISTINCT e.chat_id) AS count FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s
                AND e.turn_id = %s AND e.id <= %s''',
                (row['attempt_id'], turn_id, row['evidence_manifest']['chat_boundary'])).fetchone()['count']
            if chat_count > 1:
                return {'status': 'unavailable', 'reason': 'This turn ID is ambiguous across chats.'}
            events = db.execute('''SELECT e.id, e.chat_id, e.event FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s
                AND e.turn_id = %s AND e.id > %s AND e.id <= %s ORDER BY e.id LIMIT %s''',
                (row['attempt_id'], turn_id, cursor, row['evidence_manifest']['chat_boundary'], PAGE_SIZE + 1)).fetchall()
            if not events:
                return {'status': 'unavailable', 'reason': 'No recorded turn events at this cursor.'}
            chats = {item['chat_id'] for item in events}
            if len(chats) != 1:
                return {'status': 'unavailable', 'reason': 'This turn ID is ambiguous across chats.'}
            chat_id = events[0]['chat_id']
            reference = next((item for item in row['evidence_manifest'].get('checkpoints', [])
                              if item.get('chat_id') == chat_id), None)
            call_ids = {item['event'].get('call_id') for item in events[:PAGE_SIZE] if item['event'].get('call_id')}
            result = {'status': 'available', 'turn_id': turn_id,
                      'events': [{'id': 'chat:' + str(event['id']), 'chat_id': event['chat_id'],
                                  'event': event['event']} for event in events[:PAGE_SIZE]],
                      'next_cursor': events[PAGE_SIZE - 1]['id'] if len(events) > PAGE_SIZE else None}
        if reference and call_ids:
            result['checkpoint_tools'] = self._checkpoint_tools(reference, call_ids)
        return protect_result(result)

    def event_context(self, event_id):
        if not isinstance(event_id, str) or not re.fullmatch(r'chat:[1-9][0-9]*', event_id):
            raise ValueError('Invalid event ID.')
        target_id = int(event_id[5:])
        with connect(self.database_url) as db:
            row = self._submission(db)
            event = db.execute('''SELECT e.id, e.chat_id, e.turn_id, e.event FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s AND e.id = %s AND e.id <= %s''',
                (row['attempt_id'], target_id, row['evidence_manifest']['chat_boundary'])).fetchone()
            if not event:
                return {'status': 'unavailable', 'reason': 'Event not found.'}
            call_id = event['event'].get('call_id')
            matching = []
            if call_id:
                matching = db.execute('''SELECT id, event FROM agent_chat_events
                    WHERE chat_id = %s AND turn_id = %s AND id <= %s AND id <> %s
                    AND event->>'call_id' = %s ORDER BY id LIMIT 11''',
                    (event['chat_id'], event['turn_id'], row['evidence_manifest']['chat_boundary'], target_id, call_id)).fetchall()
            before = db.execute('SELECT id, event FROM agent_chat_events WHERE chat_id = %s AND id < %s ORDER BY id DESC LIMIT 1',
                                (event['chat_id'], target_id)).fetchone()
            after = db.execute('SELECT id, event FROM agent_chat_events WHERE chat_id = %s AND id > %s AND id <= %s ORDER BY id LIMIT 1',
                               (event['chat_id'], target_id, row['evidence_manifest']['chat_boundary'])).fetchone()
            prompt = db.execute("""SELECT id, event FROM agent_chat_events WHERE chat_id = %s AND turn_id = %s
                AND id <= %s AND event->>'type' = 'prompt' ORDER BY id LIMIT 1""",
                (event['chat_id'], event['turn_id'], target_id)).fetchone()
            reference = next((item for item in row['evidence_manifest'].get('checkpoints', [])
                              if item.get('chat_id') == event['chat_id']), None)
            def wrap(item):
                return {'id': 'chat:' + str(item['id']), 'event': item['event']} if item else None
            result = {'status': 'available', 'event': {'id': event_id, 'event': event['event']},
                      'turn_id': event['turn_id'], 'same_call_id': [wrap(item) for item in matching[:10]],
                      'same_call_id_truncated': len(matching) > 10, 'turn_prompt': wrap(prompt),
                      'preceding': wrap(before), 'following': wrap(after),
                      'note': 'Use get_turn for other events; ordering does not establish causation.'}
        if reference and call_id:
            result['checkpoint_tools'] = self._checkpoint_tools(reference, {call_id})
        return protect_result(result)

    def compare_file(self, path, start_line=1):
        from .submission_snapshot import snapshot_name
        from .snapshot_reader import compare_snapshots
        path = safe_path(path)
        if type(start_line) is not int or start_line < 1:
            raise ValueError('Invalid start line.')
        with connect(self.database_url) as db:
            row = self._submission(db)
            workspace = row['evidence_manifest']['workspace']
            initial = workspace.get('initial', {}).get('reference')
            submitted = workspace.get('submitted', {}).get('reference')
        if not initial or not submitted:
            return {'status': 'unavailable', 'reason': 'An initial or submitted snapshot is missing.'}
        if initial != snapshot_name(row['attempt_id']) or submitted != snapshot_name(self.submission_id):
            return {'status': 'unavailable', 'reason': 'Invalid submission snapshot references.'}
        return protect_result(compare_snapshots(initial, submitted, path, start_line))

    def test_results(self, cursor=0):
        if type(cursor) is not int or cursor < 0:
            raise ValueError('Invalid cursor.')
        with connect(self.database_url) as db:
            row = self._submission(db)
            events = db.execute('''SELECT e.id, e.event FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id WHERE c.attempt_id = %s
                AND e.id > %s AND e.id <= %s AND e.event->>'type' = 'tool_finished'
                AND e.event->>'name' = 'run_tests' ORDER BY e.id LIMIT %s''',
                (row['attempt_id'], cursor, row['evidence_manifest']['chat_boundary'], PAGE_SIZE + 1)).fetchall()
            result = test_summary(row['report'])
            result['recorded_test_events'] = [{'id': 'chat:' + str(item['id']), 'event': item['event'],
                'workspace_version': 'unknown'} for item in events[:PAGE_SIZE]]
            result['next_cursor'] = events[PAGE_SIZE - 1]['id'] if len(events) > PAGE_SIZE else None
            result['note'] = 'Other terminal commands may not be recorded as test events.'
        return protect_result(result)
