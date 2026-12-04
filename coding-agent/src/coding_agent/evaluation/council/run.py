"""Run one submission-scoped council with the existing model and guardrails."""

import json
import logging
import time

from langchain_core.messages import HumanMessage
from langsmith import tracing_context

from ...database.connection import connect
from ...memory import open_memory
from ...runtime.jev import check_response_safety, check_tool_output_safety, check_tool_safety
from ...runtime.model import make_model
from ...safety.response_guardrail import check_response
from ...safety.tool_guardrail import check_tool_risk
from ...safety.tool_output_guardrail import check_tool_output
from ..evaluation_tools import make_evaluation_tools
from ..evidence_reader import EvidenceReader
from .graph import TIME_LIMIT, build_council
from .report import prepare_review
from .roles import ROLES

log = logging.getLogger(__name__)


def configured_council(config, problem, rubric, submission_id, correctness):
    """Never fall back to an unguarded review when a dependency is unavailable."""
    try:
        with connect(config.checkpoint_database_url) as db:
            row = db.execute('''SELECT w.user_id FROM submissions s JOIN agent_workspaces w
                ON w.thread_id = s.attempt_id WHERE s.id = %s''', (submission_id,)).fetchone()
        if not row or not row['user_id']:
            return {'status': 'unavailable', 'reason': 'Submission ownership is unavailable.'}
        reader = EvidenceReader(config.checkpoint_database_url, row['user_id'], submission_id)
        tools = make_evaluation_tools(reader)

        class Model:
            def bind_tools(self, available):
                return make_model(config, available)

        jev_key = config.jev_api_key
        input_check = lambda call: check_tool_risk(call, problem, lambda text: check_tool_safety(text, jev_key))
        output_check = lambda name, text: check_tool_output(name, text, lambda value: check_tool_output_safety(value, jev_key))
        thread_id = 'evaluation:' + str(submission_id)
        settings = {'configurable': {'thread_id': thread_id}, 'recursion_limit': 250}
        # The private rubric and reference must never enter LangSmith traces.
        with tracing_context(enabled=False), open_memory(config.checkpoint_database_url, thread_id) as memory:
            graph = build_council(Model(), tools, input_check, output_check, memory)
            checkpoint = graph.get_state(settings)
            try:
                if checkpoint.values:
                    state = graph.invoke(None, settings) if checkpoint.next else checkpoint.values
                else:
                    checks = {key: correctness.get(key) for key in ('status', 'passed', 'total')}
                    context = json.dumps({'problem': problem, 'private_rubric': rubric,
                                          'test_overview': checks}, ensure_ascii=False)
                    initial = {'agenda': [{'role': role} for role in ROLES],
                               'messages': {role: [HumanMessage(content=context)] for role in ROLES},
                               'pending': [], 'tool_count': 0, 'model_count': 0, 'deadline': time.time() + TIME_LIMIT,
                               'findings': {}, 'sources': {}, 'gaps': [], 'progress': {}}
                    state = graph.invoke(initial, settings)
            except Exception as error:
                log.warning('Council graph interrupted: %s', type(error).__name__)
                state = dict(graph.get_state(settings).values)
                if not state:
                    raise
                state['gaps'] = list(state.get('gaps', [])) + ['The council was interrupted before completing.']
            review = prepare_review(state)
            checked = check_response(json.dumps(review['summary'], ensure_ascii=False), [],
                                     lambda value: check_response_safety(value, jev_key))
            if checked.get('status') != 'allowed':
                return {'status': 'unavailable', 'reason': 'The review safety check could not approve the report.'}
            # A safety check can redact content; only publish valid protected JSON.
            protected = json.loads(checked['content'])
            rechecked = prepare_review({'findings': {'protected': json.dumps(protected)},
                                        'sources': review['sources'], 'gaps': []})
            review['summary'] = rechecked['summary']
            if rechecked['status'] != 'ready':
                # One synthetic protected summary is expected; only its citation errors matter.
                if any('unsupported' in gap for gap in rechecked['summary']['evidence_gaps']):
                    review['status'] = 'partial'
                    review['reason'] = 'Some evidence references could not be verified after the safety check.'
            return review
    except Exception as error:
        log.warning('Council unavailable: %s', type(error).__name__)
        return {'status': 'unavailable', 'reason': 'The Review Council could not complete.'}
