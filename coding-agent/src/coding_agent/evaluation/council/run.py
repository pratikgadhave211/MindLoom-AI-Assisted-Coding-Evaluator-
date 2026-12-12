"""Run the batch-based Review Council for one owned submission."""

import json
import logging
import threading
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import tracing_context

from ...database.connection import connect
from ...memory import open_memory
from ...runtime.jev import check_response_safety
from ...runtime.model import make_text_model
from ...safety.response_guardrail import check_response
from ..submission_evidence import summarize_activity
from .batch_graph import REVIEW_TIMEOUT_SECONDS, review_batches, take_batch
from . import code_reviewer, verification_agent, collaboration_agent

log = logging.getLogger(__name__)
# Leave room for the problem, rubric, blackboard and instructions beside the batch.
INPUT_BUDGET = 60000
COUNCIL_MODEL = 'nvidia/nemotron-3.5-bolt-e4b'
COUNCIL_TOKENIZER = 'nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16'
EXPERT_MAX_TOKENS = 1500


def load_prompts():
    """Load the shared, role-specific and discussion instructions once per review."""
    folder = Path(__file__).resolve().parent / 'prompts'
    return {name: (folder / (name + '.txt')).read_text(encoding='utf-8')
            for name in ('shared', 'code', 'collaboration', 'verification', 'discussion')}


def recover_empty_review(review, recover):
    """Try one evidence-checked recovery when no expert supplied findings."""
    if review.get('blackboard'):
        return review
    try:
        text = recover()
        if isinstance(text, str) and text.strip():
            return dict(review, status='partial', blackboard=[{'expert': 'recovery', 'text': text.strip()}], recovery='used',
                        reason='The council could not complete; a limited recovery review is shown.')
    except Exception as error:
        log.warning('Council recovery unavailable: %s', type(error).__name__)
    return dict(review, status='unavailable', recovery='unavailable',
                reason='Sorry, we could not prepare detailed feedback this time. Your check results are still available.')


def configured_council(config, problem, rubric, submission_id, correctness, events, evidence_incomplete=False, statistics=None, workspace=None):
    """Protect and review frozen evidence, keeping original findings in the checkpoint."""
    try:
        with connect(config.checkpoint_database_url) as db:
            row = db.execute('''SELECT w.user_id FROM submissions s JOIN agent_workspaces w
                ON w.thread_id = s.attempt_id WHERE s.id = %s''', (submission_id,)).fetchone()
        if not row or not row['user_id']:
            return {'status': 'unavailable', 'reason': 'Submission ownership is unavailable.'}
        if config.provider != 'nvidia':
            return {'status': 'unavailable', 'reason': 'The council requires an NVIDIA API configuration.'}
        from huggingface_hub import hf_hub_download
        from huggingface_hub.errors import LocalEntryNotFoundError
        from tokenizers import Tokenizer

        try:
            path = hf_hub_download(COUNCIL_TOKENIZER, 'tokenizer.json', local_files_only=True)
        except LocalEntryNotFoundError:
            # Download only the tokenizer on the first run, then reuse the cache.
            path = hf_hub_download(COUNCIL_TOKENIZER, 'tokenizer.json')
        tokenizer = Tokenizer.from_file(path)
        count = lambda text: len(tokenizer.encode(text).ids)
        # Evidence is passed as recorded; prompt privacy is handled on input.
        protected_events = events
        privacy_gaps = []
        if evidence_incomplete:
            privacy_gaps.append('Some activity or workspace changes were not fully recorded.')
        if workspace and workspace.get('truncated'):
            privacy_gaps.append('Some workspace file context was shortened or omitted.')
        if not protected_events:
            return {'status': 'unavailable', 'reason': 'No protected submission evidence is available.'}

        prompts = load_prompts()
        model = make_text_model(config, for_report=True, timeout_seconds=REVIEW_TIMEOUT_SECONDS,
                                model_name=COUNCIL_MODEL).bind(max_tokens=EXPERT_MAX_TOKENS)
        usage_events = []
        usage_lock = threading.Lock()
        attempted_calls = [0]

        def invoke(instruction, data, policy):
            payload = json.dumps(data, ensure_ascii=False)
            if count(instruction) + count(payload) + 128 > INPUT_BUDGET:
                raise ValueError('The expert request exceeds the model input budget.')
            response = None
            try:
                with usage_lock:
                    attempted_calls[0] += 1
                # Worker threads do not inherit the parent's tracing context.
                with tracing_context(enabled=False):
                    response = model.invoke([SystemMessage(content=instruction), HumanMessage(content=payload)])
                checked = check_response(response.text, [],
                    lambda value: check_response_safety(value, config.jev_api_key, policy=policy),
                    verify_action_claims=False, mask_sensitive=False)
                if checked.get('status') != 'allowed':
                    raise ValueError('Evaluation output guardrail did not approve the response.')
                return checked['content']
            finally:
                with usage_lock:
                    usage_events.append({'type': 'model_call', 'usage': getattr(response, 'usage_metadata', None)})

        def expert(role, phase, data):
            direction = 'Review this batch independently.'
            expert_file = {'code': code_reviewer, 'verification': verification_agent,
                           'collaboration': collaboration_agent}[role]
            return invoke('\n\n'.join((prompts['shared'], expert_file.INSTRUCTIONS, direction)),
                          expert_file.prepare_input(data), role)

        # A redesigned council must not resume the old council's completed checkpoint.
        thread_id = 'evaluation:focused-v6:' + str(submission_id)
        with tracing_context(enabled=False), open_memory(config.checkpoint_database_url, thread_id) as memory:
            review = review_batches(problem, rubric, protected_events, count, expert, None,
                                    checkpointer=memory, config={'configurable': {'thread_id': thread_id}},
                                    correctness={key: correctness.get(key) for key in ('status', 'passed', 'total', 'behaviors')},
                                    statistics=statistics or {}, workspace=workspace or {})
        # Recovery is a single additional call using a bounded selection of evidence.
        if not review.get('blackboard'):
            selected = [event for event in protected_events if event.get('id') == 'submission-diff']
            selected += [event for event in protected_events if event.get('id') != 'submission-diff']
            selected, _ = take_batch(selected, count, 6000)
            review['sources'].update({str(event['id']): 'Recorded submission evidence.' for event in selected})
            if correctness.get('status') == 'completed':
                review['sources']['correctness'] = 'Recorded submission checks.'
            recovery_data = {'problem': problem, 'rubric': rubric, 'correctness': correctness,
                             'statistics': statistics or {}, 'batch': selected}
            review = recover_empty_review(review, lambda: invoke(
                prompts['shared'] + '\n\nProvide a short recovery review using only this evidence.', recovery_data, 'report'))
        # The original findings remain in the submission-specific graph checkpoint.
        review.pop('original_findings', None)
        review['summary']['evidence_gaps'].extend(dict.fromkeys(privacy_gaps))
        if privacy_gaps and review['status'] == 'ready':
            review['status'] = 'partial'
            review['reason'] = 'Some evidence could not be included in the review.'
        with usage_lock:
            recorded_usage = list(usage_events)
            calls_this_run = attempted_calls[0]
        review['model_calls'] = None if review.get('resumed') else calls_this_run
        if review.get('resumed'):
            review['model_calls_this_run'] = calls_this_run
        review['usage'] = summarize_activity(recorded_usage)['tokens']
        if (review.get('resumed') or review.get('timed_out') or len(recorded_usage) < calls_this_run) and review['usage']['coverage'] == 'complete':
            review['usage']['coverage'] = 'partial'
        if review['status'] == 'unavailable':
            return review
        checked = check_response(json.dumps(review['blackboard'], ensure_ascii=False), [],
                                 lambda value: check_response_safety(value, config.jev_api_key, policy='report'),
                                 verify_action_claims=False, mask_sensitive=False)
        if checked.get('status') != 'allowed':
            return {'status': 'unavailable', 'reason': 'The review safety check could not approve the report.'}
        board = json.loads(checked['content'])
        if not isinstance(board, list):
            raise ValueError('Invalid blackboard after safety check.')
        review['blackboard'] = board
        return review
    except Exception as error:
        log.warning('Batch council unavailable: %s', type(error).__name__)
        return {'status': 'unavailable', 'reason': 'The batch Review Council could not complete.'}
