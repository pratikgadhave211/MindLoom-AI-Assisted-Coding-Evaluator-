from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command
import time

from .graph import build_graph
from .runtime.jev import check_input_safety, check_tool_safety, check_tool_output_safety, check_response_safety
from .safety.input_guardrail import check_input
from .safety.tool_guardrail import check_tool_risk
from .safety.tool_output_guardrail import check_tool_output
from .safety.response_guardrail import check_response
from .runtime.model import make_model
from .tools import TOOLS, search_memory
from .runtime.tracing import stream_graph
from .runtime.diagnostics import log_event
from .container_workspace import Attempt, docker, launch_container


def prepare_checkpoint(graph, options, workspace=None):
    """Close unfinished tool requests without repeating their side effects."""
    snapshot = graph.get_state(options)
    state = getattr(snapshot, 'values', {})
    messages = []
    waiting = {}
    seen = set()
    repaired = False

    def close_unfinished():
        nonlocal repaired
        for call_id in waiting:
            messages.append(ToolMessage(
                content='Tool call interrupted; its outcome is unknown. Inspect the workspace before retrying.',
                tool_call_id=call_id))
            repaired = True
        waiting.clear()

    for message in state.get('messages', []):
        if isinstance(message, ToolMessage):
            if message.tool_call_id not in waiting:
                raise ValueError('Cannot resume: the saved tool call history is inconsistent.')
            del waiting[message.tool_call_id]
            messages.append(message)
            continue
        close_unfinished()
        messages.append(message)
        if isinstance(message, AIMessage):
            batch_ids = set()
            for call in message.tool_calls + message.invalid_tool_calls:
                call_id = call.get('id')
                if not call_id or call_id in batch_ids:
                    raise ValueError('Cannot resume: a saved tool call has a missing or duplicate ID.')
                batch_ids.add(call_id)
                seen.add(call_id)
                waiting[call_id] = True
    close_unfinished()

    for _, call in state.get('pending_calls', []):
        if call.get('id') not in seen:
            raise ValueError('Cannot resume: a pending tool call is missing from the saved history.')

    if snapshot.next or state.get('pending_calls') or repaired:
        if isinstance(workspace, Attempt):
            try:
                # Ensure an interrupted command is no longer changing the workspace.
                docker('restart', workspace.container)
            except Exception:
                workspace.active = False
                raise RuntimeError('Could not stop the interrupted workspace process.') from None
        graph.update_state(options, {'messages': messages, 'pending_calls': [], 'error': '', 'answer': ''},
                           as_node='finish')


def run_turn(prompt, workspace, memory, thread_id, config, publish):
    log_event('turn started', {'thread_id': thread_id, 'prompt': prompt})
    # Reuse the same model, workspace, and checkpointed graph as the CLI.
    memory_search = None
    prepare_model_context = None
    agent_tools = TOOLS
    if getattr(config, 'context_memory_enabled', False):
        from .context.runtime import create_context_handler, create_memory_search
        memory_search = create_memory_search(memory.conn, thread_id, config)
        agent_tools = TOOLS + [search_memory]
        prepare_model_context = create_context_handler(config, memory.conn, thread_id, agent_tools,
            warn=lambda message: publish({'type': 'progress_update', 'message': message}))
    model = make_model(config, agent_tools)
    safety = (lambda text: check_input_safety(text, config.jev_api_key)) if config.jev_api_key else None
    tool_safety = (lambda text: check_tool_safety(text, config.jev_api_key)) if config.jev_api_key else None
    output_safety = (lambda text: check_tool_output_safety(text, config.jev_api_key)) if config.jev_api_key else None
    response_safety = (lambda text: check_response_safety(text, config.jev_api_key)) if config.jev_api_key else None
    graph = build_graph(model, workspace=workspace, checkpointer=memory,
                        input_checker=lambda text: check_input(text, safety),
                        tool_checker=lambda call, prompt: check_tool_risk(call, prompt, tool_safety, scan_pii=False),
                        output_checker=lambda name, text: check_tool_output(name, text, output_safety, scan_pii=False),
                        response_checker=lambda text, calls: check_response(text, calls, response_safety, scan_pii=False),
                        memory_search=memory_search, prepare_model_context=prepare_model_context)
    options = {"configurable": {"thread_id": thread_id}}
    prepare_checkpoint(graph, options, workspace)

    # Debug events arrive before and after each graph step.
    names = {tool.name for tool in TOOLS} | {'invalid_tool', 'search_memory'}
    last_update = ''
    tools_since_update = 0
    tool_failed = False
    last_tool = ''
    last_tool_failed = False
    usage_calls = 0
    total_input = 0
    total_output = 0
    usage_complete = True
    graph_input = prompt
    while True:
        for event in stream_graph(graph, graph_input, config, thread_id):
            payload = event.get("payload", {})
            name = payload.get("name")
            if name == 'ask_model' and event.get('type') == 'task_result':
                response = payload.get('result', {}).get('response')
                raw_usage = response.usage_metadata if response else None
                usage = None
                keys = ('input_tokens', 'output_tokens', 'total_tokens')
                if isinstance(raw_usage, dict) and all(type(raw_usage.get(key)) is int and raw_usage[key] >= 0 for key in keys):
                    usage = {key: raw_usage[key] for key in keys}
                usage_event = {'type': 'model_call', 'usage': usage}
                if getattr(config, 'model', None):
                    usage_event['model'] = config.model
                if getattr(config, 'provider', None):
                    usage_event['provider'] = config.provider
                publish(usage_event)
                usage_calls += 1
                if usage is None:
                    usage_complete = False
                else:
                    total_input += usage['input_tokens']
                    total_output += usage['output_tokens']
                if usage_calls % 5 == 0:
                    input_price = getattr(config, 'input_price_per_million', None)
                    output_price = getattr(config, 'output_price_per_million', None)
                    estimate = None
                    if usage_complete and input_price is not None and output_price is not None:
                        estimate = (total_input * input_price + total_output * output_price) / 1000000
                    publish({'type': 'usage_update', 'model_calls': usage_calls,
                             'input_tokens': total_input if usage_complete else None,
                             'output_tokens': total_output if usage_complete else None,
                             'estimated_model_usd': estimate})
                if response and response.tool_calls:
                    message = response.text.strip()
                    next_tool = response.tool_calls[0].get('name', '')
                    milestone = next_tool in ('edit_file', 'run_tests') and next_tool != last_tool
                    ready = not last_update or tools_since_update >= 2 or tool_failed or milestone
                    if ready and message and message != last_update and '<think' not in message.lower() and '</think' not in message.lower():
                        publish({'type': 'progress_update', 'message': message[:2000]})
                        last_update = message
                        tools_since_update = 0
                        tool_failed = False
            if name not in names:
                continue
            if event.get("type") == "task":
                pending = payload.get("input", {}).get("pending_calls", [])
                call = pending[0][1] if pending else {}
                tool_event = {"type": "tool_started", "name": call.get('name') or name, "call_id": call.get("id")}
                if isinstance(call.get('args'), dict):
                    tool_event['args'] = call['args']
                path = call.get('args', {}).get('path')
                if isinstance(path, str):
                    tool_event['path'] = path[:1024]
                publish(tool_event)
            elif event.get("type") == "task_result":
                calls = payload.get("result", {}).get("tool_calls", [])
                if calls:
                    call = calls[-1]
                    tools_since_update += 1
                    last_tool_failed = call.get('status') != 'completed'
                    tool_failed = tool_failed or last_tool_failed
                    last_tool = call.get('name') or name
                    tool_event = {"type": "tool_finished", "name": last_tool, "call_id": call.get("id"),
                                  "status": call.get("status"), "result": str(call.get("result", ""))[:4096]}
                    if len(str(call.get('result', ''))) > 4096:
                        tool_event['result_truncated'] = True
                    path = call.get('args', {}).get('path')
                    if isinstance(path, str):
                        tool_event['path'] = path[:1024]
                    publish(tool_event)
        snapshot = graph.get_state(options)
        interrupts = [item for task in snapshot.tasks for item in task.interrupts]
        if not interrupts:
            break
        handler = getattr(workspace, 'approval_handler', None)
        request = interrupts[0].value
        wait_started = time.monotonic()
        decision = handler(request) if handler else {'call_id': request.get('call_id'), 'approved': False}
        decision['wait_seconds'] = max(0.0, time.monotonic() - wait_started)
        if request.get('kind') == 'continuation' and decision.get('approved') is True and isinstance(workspace, Attempt) and not workspace.active:
            # A timed-out command stops its container; reopen the same volume without replaying it.
            try:
                docker('rm', '-f', workspace.container)
                launch_container(workspace)
                workspace.active = True
            except Exception:
                raise RuntimeError('Could not reopen the workspace after the timeout; inspect it before retrying.') from None
        graph_input = Command(resume=decision)
    result = graph.get_state(options).values
    log_event('turn finished', {'thread_id': thread_id, 'answer': result.get('answer'),
                                'error': result.get('error'), 'model_calls': result.get('model_count'),
                                'tool_calls': result.get('tool_count')})
    return result
