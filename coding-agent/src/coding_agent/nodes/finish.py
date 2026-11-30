"""The finish graph node."""



def make_finish():
    def finish(state):
        return {"answer": state["response"].text, "tool_calls": state.get("tool_calls", [])}
    return finish
