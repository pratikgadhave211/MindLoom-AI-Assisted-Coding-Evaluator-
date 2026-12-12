"""The check_tool_progress graph node."""

import time
from langchain_core.messages import ToolMessage
from langgraph.types import interrupt
from ..container_workspace import Attempt
from ..runtime.progress_monitor import call_signature, command_failures, repeated_outcome, stopped_message


def make_check_tool_progress(workspace, TOOL_CALL_LIMIT, ACTIVE_TIME_LIMIT):
    def check_tool_progress(state):
        invalid, call = state["pending_calls"][0]
        if not call.get("id"):
            return {"error": "The model returned a tool request without an ID."}
        over_limit = state.get("tool_count", 0) >= TOOL_CALL_LIMIT or time.time() >= state.get("deadline", float("inf"))
        workspace_stopped = isinstance(workspace, Attempt) and not workspace.active
        if over_limit or workspace_stopped:
            reason = ("The workspace stopped after an interrupted command. Reopen it and continue?" if workspace_stopped else
                      f"I've reached {TOOL_CALL_LIMIT} tool calls. Would you like me to continue?" if state.get("tool_count", 0) >= TOOL_CALL_LIMIT else
                      "I've reached five minutes of active work. Would you like me to continue?")
            choice = interrupt({"kind": "continuation", "call_id": "run-continuation", "name": "Continue run", "args": {}, "reason": reason})
            if not isinstance(choice, dict) or choice.get("call_id") != "run-continuation" or choice.get("approved") is not True:
                messages = list(state["messages"])
                for _, item in state["pending_calls"]:
                    if item.get("id"):
                        messages.append(ToolMessage(content="Tool was not run because the turn stopped.", tool_call_id=item["id"]))
                return {"messages": messages, "pending_calls": [], "stopped": True, "error": stopped_message("The turn stopped at a progress or resource limit.", state.get("tool_calls", []))}
            return {"model_count": 0, "tool_count": 0, "progress": {}, "loop_alerts": 0,
                    "loop_review": False, "loop_window_start": len(state.get('tool_calls', [])),
                    "deadline": time.time() + ACTIVE_TIME_LIMIT}
        calls = state.get('tool_calls', [])[state.get('loop_window_start', 0):]
        if not invalid and command_failures(call, calls) >= 3:
            signature = call_signature(call)
            blocked = dict(state.get('blocked_commands', {}))
            if blocked.get(signature):
                choice = interrupt({'kind': 'command_retry', 'call_id': call['id'], 'name': 'run_command',
                                    'args': call.get('args', {}),
                                    'reason': 'This command has failed repeatedly. Run it once more?'})
                wait = max(0.0, choice.get('wait_seconds', 0)) if isinstance(choice, dict) and isinstance(choice.get('wait_seconds', 0), (int, float)) else 0
                if isinstance(choice, dict) and choice.get('call_id') == call['id'] and choice.get('approved') is True:
                    return {'loop_review': False, 'retry_approved_call': call['id'],
                            'deadline': state.get('deadline', time.time()) + wait}
                messages = list(state['messages'])
                for _, item in state['pending_calls']:
                    if item.get('id'):
                        messages.append(ToolMessage(content='Tool was not run because the user stopped the retry.', tool_call_id=item['id']))
                return {'messages': messages, 'pending_calls': [], 'stopped': True,
                        'error': stopped_message('The repeated command was not run.', state.get('tool_calls', []))}
            blocked[signature] = True
            messages = list(state['messages'])
            for _, item in state['pending_calls']:
                if item.get('id'):
                    messages.append(ToolMessage(content='Progress monitor: this command failed three times. It was not run. Inspect the error and choose a different approach.', tool_call_id=item['id']))
            return {'messages': messages, 'pending_calls': [], 'loop_review': True, 'blocked_commands': blocked}
        if call.get('name') != 'run_command' and repeated_outcome(call, calls):
            messages = list(state['messages'])
            alerts = state.get('loop_alerts', 0) + 1
            for _, item in state['pending_calls']:
                if item.get('id'):
                    messages.append(ToolMessage(content=(
                        'Progress monitor: this action has already returned the same result repeatedly. '
                        'The pending action was not run. Review the evidence: if you are stuck, stop and '
                        'explain honestly what happened; otherwise choose a genuinely different next step.'
                    ), tool_call_id=item['id']))
            if alerts >= 3:
                return {'messages': messages, 'pending_calls': [], 'stopped': True, 'loop_review': False,
                        'error': stopped_message('The agent stopped after repeatedly revisiting the same actions.', state.get('tool_calls', []))}
            return {'messages': messages, 'pending_calls': [], 'loop_review': True, 'loop_alerts': alerts}
        return {'loop_review': False}
    return check_tool_progress
