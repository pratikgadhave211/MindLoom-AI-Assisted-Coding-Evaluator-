"""The show_result graph node."""

from ..tools import validate_tool_call



def make_show_result(available_tools):
    def show_result(state):
        if state.get("error"):
            return {"answer": "", "tool_calls": state.get("tool_calls", [])}
        response = state["response"]
        if response.invalid_tool_calls:
            return {"error": "The model returned malformed tool arguments.", "answer": "", "tool_calls": []}
        try:
            calls = [validate_tool_call(call, available_tools) for call in response.tool_calls]
        except (ValueError, TypeError, AttributeError):
            return {"error": "The model returned an unknown or invalid tool request.", "answer": "", "tool_calls": []}
        return {"answer": response.text, "tool_calls": calls}
    return show_result
