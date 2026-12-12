from types import SimpleNamespace
from pathlib import Path
import json
import logging
import re

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..memory import get_evidence
from .submission_evidence import collect_changes, make_activity_evidence, make_timeline, make_turn_statistics, summarize_activity
from .council.run import configured_council
from .council.generator import configured_report
from .report_masker import mask_report
from .submission_tests import run_checks, run_visible_checks, solution_result

log = logging.getLogger(__name__)


def contains_reference(value, reference):
    """Do not return verbatim reference code supplied only to the judge."""
    lines = [line[1:].strip() for line in reference.splitlines()
             if line.startswith('+') and not line.startswith('+++') and len(line[1:].strip()) >= 12]
    fragments = {match.group(0).replace(' ', '') for line in lines
                 for match in re.finditer(r'\b[A-Za-z_]\w*\s*=\s*(?:True|False|None)\b', line)}
    def contains(item):
        if isinstance(item, str):
            return any(line in item for line in lines) or any(fragment in item.replace(' ', '') for fragment in fragments)
        if isinstance(item, list):
            return any(contains(child) for child in item)
        if isinstance(item, dict):
            return any(contains(child) for child in item.values())
        return False
    return contains(value)


def has_user_prompt(rows):
    return any(row['event'].get('type') == 'prompt' and isinstance(row['event'].get('message'), str)
               and row['event']['message'].strip() for row in rows)


def sanitize_review(process, reference):
    summary = process.get('summary')
    if not isinstance(summary, dict):
        return process
    summary = dict(summary)
    removed = False
    if isinstance(process.get('blackboard'), list):
        safe_board = [item for item in process['blackboard'] if not contains_reference(item, reference)]
        if len(safe_board) != len(process['blackboard']):
            process = dict(process, blackboard=safe_board)
            removed = True
    for group in ('observations', 'improvements', 'unresolved', 'evidence_gaps'):
        items = summary.get(group, [])
        safe = [item for item in items if not contains_reference(item, reference)]
        removed = removed or len(safe) != len(items)
        summary[group] = safe
    generated = process.get('generated_report')
    if generated:
        log.info('Report before reference filter fields=%s',
                 {key: len(value) if isinstance(value, list) else 'present' for key, value in generated.items()})
    if generated and contains_reference(generated, reference):
        process = dict(process)
        safe_report = dict(generated)
        for group, value in generated.items():
            if isinstance(value, list):
                safe_report[group] = [item for item in value if not contains_reference(item, reference)]
            elif contains_reference(value, reference):
                safe_report[group] = 'Some feedback was withheld to protect the reference solution.'
        process['generated_report'] = safe_report
        removed = True
    reference_removed = removed
    if process.get('generated_report'):
        masked_report, masked = mask_report(process['generated_report'])
        if masked:
            process = dict(process, generated_report=masked_report)
            removed = True
        log.info('Report after reference filter fields=%s',
                 {key: len(value) if isinstance(value, list) else 'present'
                  for key, value in process['generated_report'].items()})
        log.info('Report after reference filter content=%s', json.dumps(process['generated_report'], ensure_ascii=False))
    if not removed:
        return process
    return dict(process, status='partial', summary=summary,
                reason=('Some feedback was withheld because it included reference solution details.'
                        if reference_removed else 'Some implementation details were withheld from the feedback.'))


def make_quick_report(correctness, statistics, changes, incomplete, activity):
    """Save the factual result before the AI process review finishes."""
    return {'result': solution_result(correctness), 'correctness': correctness, 'statistics': statistics,
            'process_review': {'status': 'pending'}, 'changed_files': changes.get('files', []),
            'evidence': [], 'evidence_incomplete': incomplete or changes.get('incomplete', True),
            'activity_order_incomplete': any(event.get('type') in ('file_saved', 'terminal_opened') for event in activity)}


def activity_is_incomplete(events):
    """Only selected truncated tool results affect verification evidence."""
    return any(event.get('changes_tracked') is False or
               (event.get('result_truncated') is True and event.get('name') in ('edit_file', 'run_command', 'run_tests'))
               for event in events)


def evaluate_submission(config, attempt_id, submission_id, snapshot, evidence_revision, chat_revision, evidence_incomplete=False, raise_errors=False):
    """Evaluate one frozen snapshot; never run the submitted code on the host."""
    database_url = config.checkpoint_database_url
    try:
        with psycopg.connect(database_url, autocommit=True, row_factory=dict_row) as connection:
            connection.execute("UPDATE submissions SET status = 'testing' WHERE id = %s AND attempt_id = %s",
                               (submission_id, attempt_id))
            correctness = run_checks(snapshot, submission_id)
            correctness['visible_tests'] = run_visible_checks(snapshot, submission_id)
            rows = [row for row in get_evidence(SimpleNamespace(conn=connection), attempt_id)['events']
                    if row['id'] <= evidence_revision]
            activity = [row['event'] for row in rows]
            statistics = summarize_activity(activity)
            incomplete = evidence_incomplete or activity_is_incomplete(activity)
            chat_rows = connection.execute('''SELECT e.id, e.event, e.chat_id, e.turn_id FROM agent_chat_events e
                JOIN agent_chats c ON c.id = e.chat_id
                WHERE c.attempt_id = %s AND e.id <= %s ORDER BY e.id''', (attempt_id, chat_revision)).fetchall()
            conversation = [row for row in chat_rows if row['event'].get('type') in ('prompt', 'answer', 'progress_update')]
            timeline = make_timeline(conversation)
            if statistics['prompts'] and not any(row['event'].get('type') == 'prompt' for row in chat_rows):
                incomplete = True
            root = Path(__file__).resolve().parents[3] / 'challenges/flaskr-secure-search'
            template = Path(__file__).resolve().parents[4] / 'broken-repos/flaskr-secure-search'
            try:
                changes = collect_changes(snapshot, template, submission_id)
                timeline.append({'id': 'submission-diff', 'text': 'Overall submission diff; not attributed to individual prompts.\n' + changes['diff']})
            except Exception:
                changes = {'files': [], 'incomplete': True}
            quick_report = make_quick_report(correctness, statistics, changes, incomplete, activity)
            connection.execute("UPDATE submissions SET status = 'reviewing', report = %s WHERE id = %s AND attempt_id = %s",
                               (Jsonb(quick_report), submission_id, attempt_id))
            problem = (root / 'question.md').read_text(encoding='utf-8')
            challenge_settings = json.loads((root / 'predictometer.json').read_text(encoding='utf-8'))
            rubric = {'criteria': json.loads((root / 'rubric.json').read_text(encoding='utf-8')),
                      'expected_files': challenge_settings.get('expected_files', []),
                      'reference_patch': (root / 'reference' / 'reference.patch').read_text(encoding='utf-8')}
            process = (configured_council(config, problem, rubric, submission_id, correctness, timeline,
                                          incomplete or changes.get('incomplete', True), statistics,
                                          changes.get('context', {})) if has_user_prompt(chat_rows)
                       else {'status': 'unavailable', 'reason': 'No user prompts were recorded for process review.'})
            # Do not expose the private reference or its added lines in feedback.
            process = sanitize_review(process, rubric['reference_patch'])
            if process.get('status') in ('ready', 'partial'):
                try:
                    generated, usage = configured_report(config, problem, correctness, statistics, changes['files'], process)
                    process = dict(process, generated_report=generated, generator_status='ready', generator_usage=usage)
                    process = sanitize_review(process, rubric['reference_patch'])
                except Exception as error:
                    log.warning('Report generator unavailable: %s', type(error).__name__)
                    process = dict(process, generator_status='unavailable')
            summary = process.get('summary', {})
            # The application attaches recorded sources; these are not claim-level citations.
            reviewed = set(process.get('sources', {}))
            evidence = []
            for item in timeline:
                if item['id'] not in reviewed:
                    continue
                if item['id'] == 'submission-diff':
                    evidence.append({'id': item['id'], 'text': 'Submitted code changes; see changed files.'})
                    continue
                try:
                    event = json.loads(item['text'])
                except (ValueError, TypeError):
                    continue
                if not isinstance(event, dict):
                    continue
                fields = ('type', 'name', 'status', 'path', 'approved', 'result_truncated')
                safe = {key: event[key] for key in fields if key in event}
                if event.get('type') == 'prompt' and 'message' in event:
                    safe['message'] = event['message']
                if safe:
                    evidence.append({'id': item['id'], 'text': json.dumps(safe, ensure_ascii=False)})
            if correctness.get('status') == 'completed' and 'correctness' in reviewed:
                evidence.append({'id': 'correctness', 'text': json.dumps(correctness)})
            report = {'result': solution_result(correctness), 'correctness': correctness, 'statistics': statistics,
                      'process_review': process, 'changed_files': changes['files'],
                      'evidence': evidence, 'evidence_incomplete': incomplete or changes.get('incomplete', True),
                      'activity_order_incomplete': any(event.get('type') in ('file_saved', 'terminal_opened') for event in activity)}
            status = 'completed' if correctness['status'] == 'completed' else 'failed'
            connection.execute('UPDATE submissions SET status = %s, report = %s WHERE id = %s AND attempt_id = %s',
                               (status, Jsonb(report), submission_id, attempt_id))
    except Exception:
        if raise_errors:
            raise
        # Preserve a failed state if the database is still reachable.
        try:
            with psycopg.connect(database_url, autocommit=True) as connection:
                connection.execute("UPDATE submissions SET status = 'failed' WHERE id = %s AND attempt_id = %s",
                                   (submission_id, attempt_id))
        except Exception:
            pass
