import json
import time
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from langsmith import tracing_context

from .runtime.model import model_error
from .runtime.sanity import check_prompt
from .tools import TOOLS, execute_tool_call, validate_tool_call, search_memory
from .runtime.diagnostics import log_event, log_error
from .safety.privacy import RESERVED
from .safety.input_guardrail import RISK_THRESHOLD
from .safety.secret_store import write_env_secret
from .safety.tool_policy import check_tool_call
from .runtime.progress_monitor import call_signature, record_failure, feedback, stopped_message
from .container_workspace import Attempt
from .nodes.check_prompt import make_check
from .nodes.input_guardrail import make_check_input_guardrail
from .nodes.reject_input import make_reject_input
from .nodes.ask_model import make_ask_model
from .nodes.show_result import make_show_result
from .nodes.check_tool_progress import make_check_tool_progress
from .nodes.execute_tool import make_execute_tool
from .nodes.finish import make_finish

MODEL_CALL_LIMIT = 25
TOOL_CALL_LIMIT = 50
ACTIVE_TIME_LIMIT = 300
GUARDRAIL_MESSAGE = "I can't help with that request. Please rephrase it or provide more context so I can help."
ORIGINAL_INSTRUCTIONS = "You are a coding assistant. Inspect and edit the workspace using the available tools. Run tests when appropriate. Report actual tool results and do not claim tests passed if they failed or were not run."
INSTRUCTIONS = ORIGINAL_INSTRUCTIONS + (
    " Give brief user-facing progress updates when you have a useful finding, decision, blocker, "
    "or are starting verification. Explain what you learned and what you plan to do next; "
    "do not merely narrate tool names or every tool call. "
    "When continuing, include the update with the next tool request. "
    "Workspace commands start in /workspace/challenge. "
    "Base claims on actual results and do not reveal private reasoning. "
    "Use set_env_secret to place a secret placeholder in the root .env when the user asks. "
    "Never write placeholders using edit_file or run_command. Report only actual tool results."
)


# The graph passes this small shared state between its steps.
class AgentState(TypedDict, total=False):
    prompt: str
    answer: str
    tool_calls: list
    error: str
    response: Any
    input_guardrail: dict
    messages: list
    model_count: int
    tool_count: int
    pending_calls: list
    deadline: float
    progress: dict
    stopped: bool
    loop_review: bool
    loop_alerts: int
    loop_window_start: int
    blocked_commands: dict
    retry_approved_call: str | None


def build_graph(model, workspace=None, checkpointer=None, input_checker=None, tool_checker=None, output_checker=None, response_checker=None,
                prepare_model_context=None, memory_search=None):
    available_tools = TOOLS + [search_memory] if memory_search is not None else TOOLS

    def tool_decision(call, checker):
        if memory_search is None:
            return check_tool_call(call, checker)
        return check_tool_call(call, checker, available_tools)
    # Step 1: check the user's prompt before contacting the model.
    check = make_check(prepare_model_context, INSTRUCTIONS, ORIGINAL_INSTRUCTIONS, ACTIVE_TIME_LIMIT)

    check_input_guardrail = make_check_input_guardrail(input_checker)

    reject_input = make_reject_input(GUARDRAIL_MESSAGE)

    # Step 3: ask the model to answer or choose from the available tools.
    ask_model = make_ask_model(model, prepare_model_context, response_checker, MODEL_CALL_LIMIT, ACTIVE_TIME_LIMIT)

    # Step 4: show validated requests without running any tools.
    show_result = make_show_result(available_tools)

    # Pause before entering the tool node so different approval types cannot reorder.
    check_tool_progress = make_check_tool_progress(workspace, TOOL_CALL_LIMIT, ACTIVE_TIME_LIMIT)

    # Run one requested tool per step so the trace can show its actual name.
    execute_tool = make_execute_tool(workspace, tool_checker, tool_decision, available_tools, memory_search,
                                    execute_tool_call, output_checker, record_failure, ACTIVE_TIME_LIMIT)

    def next_tool(state):
        invalid, call = state["pending_calls"][0]
        name = call.get("name")
        if invalid or name not in tool_names:
            return "invalid_tool"
        return name

    def after_model(state):
        if state.get("error") or workspace is None:
            return "show_result"
        if state.get("pending_calls"):
            return "check_tool_progress"
        return "finish"

    def after_tool(state):
        if state.get("error"):
            return END
        if state.get("pending_calls"):
            return "check_tool_progress"
        return "ask_model"

    finish = make_finish()

    graph = StateGraph(AgentState)
    graph.add_node("check_prompt", check)
    graph.add_node("input_guardrail", check_input_guardrail)
    graph.add_node("reject_input", reject_input)
    graph.add_node("ask_model", ask_model)
    graph.add_node("show_result", show_result)
    graph.add_node("check_tool_progress", check_tool_progress)
    tool_names = {item.name for item in available_tools}
    for name in tool_names:
        graph.add_node(name, execute_tool)
    graph.add_node("invalid_tool", execute_tool)
    graph.add_node("finish", finish)
    graph.add_edge(START, "check_prompt")
    graph.add_conditional_edges("check_prompt", lambda state: "show_result" if state.get("error") else "input_guardrail")
    graph.add_conditional_edges("input_guardrail", lambda state: "reject_input"
                                if state.get("input_guardrail", {}).get("flagged") is True else "ask_model")
    graph.add_edge("reject_input", END)
    graph.add_conditional_edges("ask_model", after_model)
    graph.add_conditional_edges("check_tool_progress", lambda state: END if state.get("error") else
                                "ask_model" if state.get("loop_review") else next_tool(state))
    for name in tool_names | {"invalid_tool"}:
        graph.add_conditional_edges(name, after_tool)
    graph.add_edge("show_result", END)
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
