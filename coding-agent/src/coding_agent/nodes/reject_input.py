"""The reject_input graph node."""

from langchain_core.messages import AIMessage


def make_reject_input(GUARDRAIL_MESSAGE):
    def reject_input(state):
        """Reply without calling the model when the input guardrail flags a prompt."""
        return {"answer": GUARDRAIL_MESSAGE,
                "messages": list(state["messages"]) + [AIMessage(content=GUARDRAIL_MESSAGE)]}
    return reject_input
