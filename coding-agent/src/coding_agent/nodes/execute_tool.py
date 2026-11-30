"""The execute_tool graph node."""

import json
import time
from langchain_core.messages import ToolMessage
from langgraph.types import interrupt
from langsmith import tracing_context
from ..container_workspace import Attempt
from ..tools import validate_tool_call
from ..safety.secret_store import write_env_secret
from ..safety.privacy import RESERVED
from ..runtime.progress_monitor import feedback
from ..runtime.diagnostics import log_event


def make_execute_tool(workspace, tool_checker, tool_decision, available_tools, memory_search,
                      execute_tool_call, output_checker, record_failure, ACTIVE_TIME_LIMIT):
    def execute_tool(state):
        invalid, call = state["pending_calls"][0]
        progress = state.get("progress", {})
        reset = False
        reset_deadline = None
        wait_seconds = 0.0
        log_event('tool request', call)
        pending = state["pending_calls"][1:]
        messages = list(state["messages"])
        results = list(state.get("tool_calls", []))
        risk_checker = (lambda validated: tool_checker(validated, state["prompt"])) if tool_checker else None
        decision = tool_decision(call, risk_checker) if not invalid else {"decision": "block", "reason": "Invalid tool request."}
        if not invalid and decision["decision"] == "approval":
            approval = interrupt({"call_id": call.get("id"), "name": call.get("name"),
                                  "args": call.get("args"), "reason": decision["reason"]})
            if isinstance(approval, dict) and isinstance(approval.get("wait_seconds"), (int, float)):
                wait_seconds = max(0.0, approval["wait_seconds"])
            if not isinstance(approval, dict) or approval.get("call_id") != call.get("id") or approval.get("approved") is not True:
                decision = {"decision": "block", "reason": "The user rejected or did not approve this action."}
            else:
                reset = True
                reset_deadline = time.time() + ACTIVE_TIME_LIMIT
                # Policy is rechecked after resuming; approval never overrides a hard block.
                decision = tool_decision(call, risk_checker)
        deadline = reset_deadline if reset else state.get("deadline", float("inf")) + wait_seconds
        if invalid:
            if not call.get("id"):
                return {"error": "The model returned a malformed tool request without an ID."}
            result = {"id": call["id"], "name": call.get("name") or "unknown", "args": {}, "status": "error", "result": "Invalid tool request: malformed arguments."}
        elif decision["decision"] == "block":
            result = {"id": call.get("id"), "name": call.get("name") or "unknown", "args": call.get("args", {}),
                      "status": "error", "result": "Tool call blocked: " + decision["reason"]}
        elif time.time() >= deadline:
            result = {"id": call["id"], "name": call.get("name") or "unknown", "args": call.get("args", {}),
                      "status": "error", "result": "Tool was not run: active-time limit reached."}
        else:
            try:
                args = call.get("args", {})
                if call.get("name") == "search_memory" and memory_search is not None:
                    result = validate_tool_call(call, available_tools)
                    try:
                        matches = memory_search(args["query"])
                        result.update(status="completed", result=json.dumps(matches, ensure_ascii=False, default=str))
                    except Exception:
                        result.update(status="error", result="Memory search is temporarily unavailable.")
                elif call.get("name") == "set_env_secret":
                    result = validate_tool_call(call)
                    store = getattr(workspace, "secret_store", None)
                    message = write_env_secret(workspace, store, args["name"], args["placeholder"]) if store else "The secret was not written: placeholder unavailable."
                    result.update(status="completed" if message.startswith("The secret was written") else "error", result=message)
                elif call.get("id") and call.get("name") in ("edit_file", "run_command") and any(
                    RESERVED.search(value) for value in args.values() if isinstance(value, str)
                ):
                    result = {"id": call["id"], "name": call["name"], "args": args, "status": "error",
                              "result": "Privacy placeholder resolution is not available. The secret was not written."}
                else:
                    # Tool internals can contain raw output; trace only after protection.
                    with tracing_context(enabled=False):
                        if isinstance(workspace, Attempt):
                            result = execute_tool_call(workspace, call, timeout_seconds=max(0.01, deadline - time.time()))
                        else:
                            result = execute_tool_call(workspace, call)
            except (ValueError, TypeError, AttributeError):
                if not call.get("id"):
                    return {"error": "The model returned a tool request without an ID."}
                result = {"id": call["id"], "name": call.get("name", "unknown"), "args": call.get("args", {}), "status": "error", "result": "Invalid tool request."}
        if output_checker is not None:
            # Terminal results also carry a raw duplicate in "output".
            result.pop("output", None)
            try:
                checked = output_checker(result["name"], result["result"])
                result["result"] = checked["content"]
                if checked["status"] != "allowed":
                    result["status"] = "error"
            except Exception:
                result["status"] = "error"
                result["result"] = "Tool result withheld: output safety check unavailable."
        next_progress = record_failure({} if reset else progress, call, result)
        guidance = feedback(next_progress, 0 if reset else state.get("model_count", 0))
        if guidance:
            result["result"] += "\n\n" + guidance
        log_event('tool result', result)
        results.append(result)
        messages.append(ToolMessage(content=result["result"], tool_call_id=result["id"]))
        update = {"messages": messages, "tool_calls": results, "pending_calls": pending,
                  "tool_count": (0 if reset else state.get("tool_count", 0)) + 1, "progress": next_progress}
        if reset:
            update.update(model_count=0, deadline=deadline)
        elif wait_seconds:
            update["deadline"] = state.get("deadline", time.time()) + wait_seconds
        return update
    return execute_tool
