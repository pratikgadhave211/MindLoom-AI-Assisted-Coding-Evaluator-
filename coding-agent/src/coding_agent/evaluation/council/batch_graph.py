"""Review evidence in sequential batches using independent experts."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .roles import ROLES

log = logging.getLogger(__name__)

BLACKBOARD_LIMIT = 16000
BATCH_TOKEN_LIMIT = 50000
REVIEW_TIMEOUT_SECONDS = 60


class BatchState(TypedDict, total=False):
    remaining: list
    batch: list
    blackboard: list
    original_findings: list
    sources: dict
    initial: dict
    discussed: dict
    gaps: list
    batches_reviewed: int
    stop: bool
    successful_reviews: int
    deadline: float
    timed_out: bool


def empty_board():
    return []


def encoded(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def take_batch(events, count, limit):
    """Keep evidence in order and split a large event without changing its ID."""
    remaining = list(events)
    batch = []
    while remaining:
        event = remaining[0]
        turn_id = event.get('turn_id')
        if batch and turn_id:
            turn = []
            for item in remaining:
                if item.get('turn_id') != turn_id:
                    break
                turn.append(item)
            if count(encoded(turn)) <= limit and count(encoded(batch + turn)) > limit:
                break
        if count(encoded(batch + [event])) <= limit:
            batch.append(remaining.pop(0))
            continue
        if batch:
            break
        text = event.get('text')
        if not isinstance(text, str) or len(text) < 2:
            break
        low, high = 0, len(text) - 1
        while low < high:
            middle = (low + high + 1) // 2
            if count(encoded([dict(event, text=text[:middle], partial=True)])) <= limit:
                low = middle
            else:
                high = middle - 1
        if low:
            batch.append(dict(event, text=text[:low], partial=True))
            remaining[0] = dict(event, text=text[low:], partial=True)
        break
    return batch, remaining


def review_batches(problem, rubric, events, count_tokens, expert, compact, batch_limit=BATCH_TOKEN_LIMIT,
                   blackboard_limit=BLACKBOARD_LIMIT, checkpointer=None, config=None,
                   timeout_seconds=REVIEW_TIMEOUT_SECONDS, correctness=None, statistics=None, workspace=None):
    """Review conversation batches and run code and verification once."""

    def next_batch(state):
        if time.time() >= state['deadline']:
            return {'stop': True, 'timed_out': True, 'gaps': state['gaps'] + ['Council review time limit reached.']}
        batch, remaining = take_batch(state['remaining'], count_tokens, batch_limit)
        if not batch:
            return {'stop': True, 'gaps': state['gaps'] + ['Evidence could not fit the batch budget.']}
        sources = dict(state['sources'])
        if correctness and correctness.get('status') == 'completed':
            sources['correctness'] = 'Recorded submission checks.'
        sources.update({str(event['id']): 'Recorded submission evidence.' for event in batch})
        log.info('Council batch=%s evidence=%s remaining=%s', state['batches_reviewed'] + 1, len(batch), len(remaining))
        return {'batch': batch, 'remaining': remaining, 'sources': sources}

    def run_round(state, phase):
        data = {'problem': problem, 'rubric': rubric, 'blackboard': [], 'batch': state['batch'],
                'correctness': correctness or {}, 'statistics': statistics or {}, 'workspace': workspace or {}}
        replies, gaps = {}, list(state['gaps'])
        if state.get('timed_out') or time.time() >= state['deadline']:
            return {'discussed' if phase == 'discussion' else 'initial': {}, 'timed_out': True,
                    'gaps': gaps + ['Council review time limit reached.']}
        # Three bounded requests run concurrently; each sees the same starting state.
        pool = ThreadPoolExecutor(max_workers=3)
        try:
            def run_expert(role):
                started = time.monotonic()
                log.info('Council expert=%s phase=%s started', role, phase)
                try:
                    result = expert(role, phase, data)
                    log.info('Council expert=%s phase=%s completed seconds=%.2f', role, phase, time.monotonic() - started)
                    return result
                except Exception as error:
                    log.warning('Council expert=%s phase=%s failed error=%s seconds=%.2f', role, phase, type(error).__name__, time.monotonic() - started)
                    raise
            roles = ['collaboration']
            if state['batches_reviewed'] == 0:
                roles.append('verification')
            if not state['remaining']:
                roles.append('code')
            jobs = {role: pool.submit(run_expert, role) for role in roles}
            completed, pending = wait(jobs.values(), timeout=max(0, state['deadline'] - time.time()))
            for role, job in jobs.items():
                if job not in completed:
                    log.warning('Council expert=%s phase=%s timed out', role, phase)
                    gaps.append(f'{role} expert did not finish the {phase} round before the time limit.')
                    continue
                try:
                    value = job.result()
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError('Expert returned no text')
                    replies[role] = value.strip()
                except Exception:
                    gaps.append(f'{role} expert could not complete the {phase} round.')
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return {'initial' if phase == 'review' else 'discussed': replies, 'gaps': gaps,
                'timed_out': bool(pending) or time.time() >= state['deadline']}

    def merge_findings(state):
        batch = state['batches_reviewed'] + 1
        board = [item for item in state['blackboard'] if item['batch'] != batch]
        original = list(state['original_findings'])
        successes = state['successful_reviews']
        for role in ROLES:
            result = state['initial'].get(role)
            if result is not None:
                board.append({'batch': batch, 'expert': role, 'text': result})
                original.append({'batch': state['batches_reviewed'] + 1, 'expert': role,
                                 'initial': state['initial'].get(role),
                                 'findings': result})
                successes += 1
        log.info('Council findings collected=%s', len(board))
        return {'blackboard': board, 'original_findings': original, 'successful_reviews': successes,
                'batches_reviewed': state['batches_reviewed'] + 1}

    def compact_board(state):
        board = state['blackboard']
        if state.get('timed_out') or time.time() >= state['deadline']:
            return {'stop': True, 'timed_out': True, 'gaps': state['gaps'] + ['Council review time limit reached.']}
        if len(encoded(board)) <= blackboard_limit:
            return {}
        return {'stop': True, 'gaps': state['gaps'] + ['Blackboard size limit reached; later batches were not reviewed.']}

    def after_batch(state):
        return END if state.get('stop') or not state['remaining'] else 'next_batch'

    graph = StateGraph(BatchState)
    graph.add_node('next_batch', next_batch)
    graph.add_node('review', lambda state: run_round(state, 'review'))
    graph.add_node('merge', merge_findings)
    graph.add_node('compact', compact_board)
    graph.add_edge(START, 'next_batch')
    graph.add_conditional_edges('next_batch', lambda state: END if state.get('stop') else 'review')
    graph.add_edge('review', 'merge')
    graph.add_edge('merge', 'compact')
    graph.add_conditional_edges('compact', after_batch)
    app = graph.compile(checkpointer=checkpointer)
    initial = {'remaining': list(events), 'blackboard': empty_board(), 'original_findings': [],
               'sources': {}, 'initial': {}, 'discussed': {}, 'gaps': [], 'batches_reviewed': 0,
               'successful_reviews': 0, 'stop': False, 'deadline': time.time() + timeout_seconds, 'timed_out': False}
    settings = dict(config or {})
    settings['recursion_limit'] = 10000
    snapshot = app.get_state(settings) if checkpointer and config else None
    try:
        state = (app.invoke(None, settings) if snapshot.next else snapshot.values) if snapshot and snapshot.values else app.invoke(initial, settings)
    except Exception:
        state = dict(initial, **(app.get_state(settings).values or {})) if checkpointer and config else dict(initial)
        state['gaps'] = list(state.get('gaps', [])) + ['The council was interrupted before all batches were reviewed.']
    gaps = list(dict.fromkeys(state['gaps']))
    if state.get('timed_out') and not any('time limit' in gap for gap in gaps):
        gaps.append('Council review time limit reached.')
    summary = {'observations': [], 'improvements': [], 'unresolved': [], 'evidence_gaps': gaps}
    status = 'unavailable' if not state['blackboard'] else 'partial' if gaps or state.get('stop') else 'ready'
    result = {'status': status, 'summary': summary, 'blackboard': state['blackboard'], 'sources': state['sources'],
              'batches_reviewed': state['batches_reviewed'], 'original_findings': state['original_findings'],
              'tool_calls': 0, 'resumed': bool(snapshot and snapshot.values), 'timed_out': state.get('timed_out', False)}
    if status != 'ready':
        result['reason'] = 'Some evidence or expert feedback could not be reviewed.'
    return result
