"""The check_tool_progress graph node."""

import time
from langchain_core.messages import ToolMessage
from langgraph.types import interrupt
from ..container_workspace import Attempt
from ..runtime.progress_monitor import call_signature, stopped_message


def make_check_tool_progress(workspace, TOOL_CALL_LIMIT, ACTIVE_TIME_LIMIT):
    def check_tool_progress(state):
        invalid, call = state["pending_calls"][0]
        if not call.get("id"):
            return {"error": "The model returned a tool request without an ID."}
        progress = state.get("progress", {})
        repeated = (state.get("model_count", 0) >= 5 and progress.get("count", 0) >= 10
                    and progress.get("call_signature") == call_signature(call))
        over_limit = state.get("tool_count", 0) >= TOOL_CALL_LIMIT or time.time() >= state.get("deadline", float("inf"))
        workspace_stopped = isinstance(workspace, Attempt) and not workspace.active
        if repeated or over_limit or workspace_stopped:
            reason = ("The workspace stopped after an interrupted command. Reopen it and continue?" if workspace_stopped else
                      f"I've repeated the same action {progress['count']} times and received the same result. Would you like me to continue?" if repeated else
                      f"I've reached {TOOL_CALL_LIMIT} tool calls. Would you like me to continue?" if state.get("tool_count", 0) >= TOOL_CALL_LIMIT else
                      "I've reached five minutes of active work. Would you like me to continue?")
            choice = interrupt({"kind": "continuation", "call_id": "run-continuation", "name": "Continue run", "args": {}, "reason": reason})
            if not isinstance(choice, dict) or choice.get("call_id") != "run-continuation" or choice.get("approved") is not True:
                messages = list(state["messages"])
                for _, item in state["pending_calls"]:
                    if item.get("id"):
                        messages.append(ToolMessage(content="Tool was not run because the turn stopped.", tool_call_id=item["id"]))
                return {"messages": messages, "pending_calls": [], "stopped": True, "error": stopped_message("The turn stopped at a progress or resource limit.", state.get("tool_calls", []))}
            return {"model_count": 0, "tool_count": 0, "progress": {}, "deadline": time.time() + ACTIVE_TIME_LIMIT}
        return {}
    return check_tool_progress
