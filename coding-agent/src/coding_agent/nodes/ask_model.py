"""The ask_model graph node."""

import time
from langgraph.types import interrupt
from langsmith import tracing_context
from ..runtime.model import model_error
from ..runtime.diagnostics import log_event, log_error
from ..runtime.progress_monitor import stopped_message


def make_ask_model(model, prepare_model_context, response_checker, MODEL_CALL_LIMIT, ACTIVE_TIME_LIMIT):
    def ask_model(state):
        reset = False
        reset_deadline = None
        if state.get("model_count", 0) >= MODEL_CALL_LIMIT or time.time() >= state.get("deadline", float("inf")):
            reason = (f"I've reached {MODEL_CALL_LIMIT} model calls. Would you like me to continue?" if state.get("model_count", 0) >= MODEL_CALL_LIMIT else
                      "I've reached five minutes of active work. Would you like me to continue?")
            decision = interrupt({"kind": "continuation", "call_id": "run-continuation", "name": "Continue run", "args": {}, "reason": reason})
            if not isinstance(decision, dict) or decision.get("call_id") != "run-continuation" or decision.get("approved") is not True:
                return {"stopped": True, "error": stopped_message("The turn stopped at its model-call or active-time limit.", state.get("tool_calls", []))}
            reset = True
            reset_deadline = time.time() + ACTIVE_TIME_LIMIT
        try:
            messages = state["messages"]
            if prepare_model_context is not None:
                try:
                    model_messages = prepare_model_context(messages)
                except Exception:
                    return {"error": "Could not safely prepare the conversation context. Please try again."}
            else:
                model_messages = messages
            # Provider traces can contain raw text; graph events get only the checked response.
            with tracing_context(enabled=False):
                response = model.invoke(model_messages)
            if response_checker is not None:
                try:
                    checked = response_checker(response.text, state.get("tool_calls", []))
                    content = checked["content"]
                except Exception:
                    content = "Response withheld because the safety check could not approve it."
                response = response.model_copy(update={"content": content, "additional_kwargs": {}, "response_metadata": {}})
            log_event('model response', {'content': response.text, 'tool_calls': response.tool_calls,
                                         'invalid_tool_calls': response.invalid_tool_calls,
                                         'usage': response.usage_metadata})
            pending = [(True, call) for call in response.invalid_tool_calls]
            pending += [(False, call) for call in response.tool_calls]
            update = {"response": response, "messages": messages + [response], "model_count": (0 if reset else state.get("model_count", 0)) + 1, "pending_calls": pending}
            if reset:
                update.update(tool_count=0, deadline=reset_deadline, progress={}, loop_alerts=0, loop_review=False,
                              loop_window_start=len(state.get('tool_calls', [])))
            return update
        except Exception as error:
            log_error('model error', error)
            return {"error": model_error(error)}
    return ask_model
