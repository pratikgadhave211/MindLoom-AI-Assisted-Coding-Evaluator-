"""Count request tokens and keep complete tool-call groups together."""

import json
from dataclasses import dataclass

from langchain_core.messages import AIMessage, ToolMessage


@dataclass(frozen=True)
class ContextBudget:
    window: int
    output_reserve: int
    safety_margin: int
    trigger_percent: int = 75

    def __post_init__(self):
        if self.window <= 0 or self.output_reserve < 0 or self.safety_margin < 0 or not 1 <= self.trigger_percent <= 100:
            raise ValueError("The context budget values are invalid.")
        if self.output_reserve + self.safety_margin >= self.window:
            raise ValueError("The context window must leave room for input.")


@dataclass(frozen=True)
class RequestSize:
    input_tokens: int
    total_tokens: int


def count_request(messages, tools, count_tokens, budget):
    """Estimate the full serialized input; keep output and safety space separate."""
    payload = {"messages": [message.model_dump(mode="json") for message in messages], "tools": tools}
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
    size = count_tokens(text)
    if type(size) is not int or size < 0:
        raise ValueError("The token counter returned an invalid count.")
    return RequestSize(size, size + budget.output_reserve + budget.safety_margin)


def group_messages(messages):
    """Keep an assistant's complete tool-call batch and its results as one group."""
    groups = []
    pending = set()
    for message in messages:
        if isinstance(message, ToolMessage):
            if message.tool_call_id not in pending:
                raise ValueError("Conversation contains an unmatched tool result.")
            groups[-1].append(message)
            pending.remove(message.tool_call_id)
            continue
        if pending:
            raise ValueError("Conversation contains unfinished tool calls.")
        groups.append([message])
        if isinstance(message, AIMessage):
            calls = message.tool_calls + message.invalid_tool_calls
            ids = [call.get("id") for call in calls]
            if any(not item for item in ids) or len(ids) != len(set(ids)):
                raise ValueError("Conversation contains invalid tool-call IDs.")
            pending = set(ids)
    if pending:
        raise ValueError("Conversation contains unfinished tool calls.")
    return groups


def select_recent(groups, token_limit, count_group):
    """Select a chronological suffix of complete groups without exceeding its budget."""
    recent = []
    used = 0
    for group in reversed(groups):
        size = count_group(group)
        if size < 0 or used + size > token_limit:
            break
        recent.append(group)
        used += size
    return list(reversed(recent))
