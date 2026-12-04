"""A bounded, separate LangGraph for the evaluation council."""

import json
import time
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from ...runtime.progress_monitor import feedback
from .roles import INSTRUCTIONS, ROLES
from .tools import ask_expert, run_checked

TOOL_LIMIT = 25
MODEL_LIMIT = 40
TIME_LIMIT = 300


class CouncilState(TypedDict, total=False):
    agenda: list
    current: dict
    messages: dict
    pending: list
    call: dict
    tool_count: int
    model_count: int
    deadline: float
    findings: dict
    sources: dict
    gaps: list
    progress: dict
    limit_used: bool
    usage_events: list


def evidence_ids(call, value):
    """Trust only source fields supplied by our reader, not IDs inside user content."""
    if not isinstance(value, dict):
        return set()
    name = call.get('name')
    if name == 'compare_file':
        path = call.get('args', {}).get('path')
        return {ref for ref in value.get('evidence_ids', [])
                if isinstance(path, str) and ref in ('initial-file:' + path, 'submitted-file:' + path)}
    if name == 'get_test_results':
        events = value.get('recorded_test_events', [])
        refs = {'correctness'} if value.get('evidence_id') == 'correctness' else set()
    elif name == 'get_turn':
        events, refs = value.get('events', []), set()
    elif name == 'get_event_context':
        events = [value.get('event'), value.get('turn_prompt'), value.get('preceding'), value.get('following')]
        events += value.get('same_call_id', [])
        refs = set()
    else:
        return set()
    if isinstance(events, list):
        for event in events:
            if isinstance(event, dict) and isinstance(event.get('id'), str) and event['id'].startswith('chat:'):
                refs.add(event['id'])
    return refs


def request_chain(current):
    """Find experts already waiting on this chain of questions."""
    roles = set()
    while isinstance(current, dict):
        roles.add(current.get('role'))
        current = current.get('parent')
    return roles


def build_council(model, evidence_tools, input_checker, output_checker, checkpointer=None):
    """Build the graph; a single node reserves each call before it is executed."""
    tools = list(evidence_tools) + [ask_expert]
    by_name = {tool.name: tool for tool in tools}
    bound = model.bind_tools(tools)

    def select(state):
        agenda = list(state['agenda'])
        current = agenda.pop(0)
        return {'current': current, 'agenda': agenda}

    def think(state):
        role = state['current']['role']
        if state['model_count'] >= MODEL_LIMIT or time.time() >= state['deadline']:
            return {'agenda': [], 'pending': [], 'gaps': state['gaps'] + ['Council time or model-call limit reached.']}
        messages = dict(state['messages'])
        history = list(messages.get(role, []))
        question = state['current'].get('question')
        if question:
            history.append(HumanMessage(content='A colleague asks: ' + question))
        status = f"Council tool calls: {state['tool_count']}/{TOOL_LIMIT}; remaining: {TOOL_LIMIT - state['tool_count']}."
        if state['tool_count'] >= TOOL_LIMIT:
            status += ' No more tools are available. Return your findings now.'
        note = feedback(state.get('progress', {}), state['model_count'])
        response = bound.invoke([SystemMessage(content=INSTRUCTIONS + ' Your role: ' + ROLES[role] + ' ' + status + ' ' + note)] + history)
        usage_events = list(state.get('usage_events', [])) + [{'type': 'model_call', 'usage': response.usage_metadata}]
        history.append(response)
        messages[role] = history
        calls = list(response.tool_calls or [])
        for item in response.invalid_tool_calls or []:
            calls.append({'id': item.get('id') or 'invalid-tool-call', 'name': '', 'args': {}})
        if calls:
            return {'messages': messages, 'pending': calls, 'model_count': state['model_count'] + 1,
                    'usage_events': usage_events}
        findings = dict(state['findings'])
        findings[role] = response.text
        agenda = list(state['agenda'])
        sender = state['current'].get('sender')
        if sender:
            checked = output_checker('expert_response', response.text)
            reply = checked.get('content', '') if checked.get('status') == 'allowed' else 'The colleague response was withheld.'
            messages[sender] = list(messages.get(sender, [])) + [HumanMessage(content='Colleague response: ' + reply)]
            parent = dict(state['current'].get('parent') or {'role': sender})
            parent.pop('waiting', None)
            parent['question'] = None
            agenda.insert(0, parent)
        return {'messages': messages, 'findings': findings, 'agenda': agenda,
                'model_count': state['model_count'] + 1, 'usage_events': usage_events}

    def reserve(state):
        pending = list(state['pending'])
        call = pending.pop(0)
        return {'pending': pending, 'call': call,
                'tool_count': min(TOOL_LIMIT, state['tool_count'] + 1)}

    def execute(state):
        call = state['call']
        role = state['current']['role']
        current = dict(state['current'])
        messages = dict(state['messages'])
        history = list(messages[role])
        gaps = list(state['gaps'])
        agenda = list(state['agenda'])
        sources = dict(state['sources'])
        progress = state.get('progress', {})
        if time.time() >= state['deadline']:
            result = {'status': 'error', 'result': 'Council time limit reached.'}
        elif state['tool_count'] >= TOOL_LIMIT and state.get('limit_used'):
            result = {'status': 'error', 'result': 'Council tool-call limit reached.'}
        elif call.get('name') not in by_name or (role == 'collaboration' and call.get('name') == 'compare_file'):
            result = {'status': 'error', 'result': 'Unknown tool.'}
        else:
            result, progress = run_checked(call, tools, input_checker, output_checker, progress)
        if result['status'] == 'completed':
            try:
                data = json.loads(result['result'])
                if isinstance(data, dict) and data.get('status') == 'unavailable':
                    gaps.append('Some requested evidence was unavailable.')
                else:
                    for ref in evidence_ids(call, data):
                        sources[ref] = 'Evidence retrieved by the Review Council.'
            except (ValueError, TypeError):
                if call['name'] != 'ask_expert':
                    gaps.append('A tool result could not be read completely.')
            if call['name'] == 'ask_expert':
                target = call['args'].get('expert')
                question = call['args'].get('question', '')
                if (not current.get('waiting') and target in ROLES and target not in request_chain(current)
                        and isinstance(question, str) and len(question) <= 2000):
                    checked = output_checker('expert_question', question)
                    if checked.get('status') == 'allowed':
                        parent = dict(current, question=None)
                        parent.pop('waiting', None)
                        agenda.insert(0, {'role': target, 'sender': role, 'question': checked['content'], 'parent': parent})
                        current['waiting'] = True
                    else:
                        result = {'status': 'error', 'result': 'Expert question was withheld by the safety check.'}
                else:
                    result = {'status': 'error', 'result': 'Choose a different expert and a short question.'}
        if result['status'] != 'completed':
            gaps.append(result['result'])
        history.append(ToolMessage(content=result['result'], tool_call_id=call.get('id', 'invalid')))
        messages[role] = history
        update = {'messages': messages, 'agenda': agenda, 'sources': sources, 'gaps': gaps, 'progress': progress,
                  'current': current}
        if state['tool_count'] == TOOL_LIMIT:
            update['limit_used'] = True
        if not state['pending'] and not current.get('waiting'):
            agenda.insert(0, dict(current, question=None))
        return update

    def after_think(state):
        return 'reserve' if state.get('pending') else ('select' if state.get('agenda') else END)

    def after_tool(state):
        return 'reserve' if state.get('pending') else ('select' if state.get('agenda') else END)

    graph = StateGraph(CouncilState)
    graph.add_node('select', select)
    graph.add_node('think', think)
    graph.add_node('reserve', reserve)
    graph.add_node('execute', execute)
    graph.add_edge(START, 'select')
    graph.add_edge('select', 'think')
    graph.add_conditional_edges('think', after_think)
    graph.add_edge('reserve', 'execute')
    graph.add_conditional_edges('execute', after_tool)
    return graph.compile(checkpointer=checkpointer)
