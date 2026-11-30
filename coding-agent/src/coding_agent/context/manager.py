"""Prepare a smaller model request without changing the checkpointed history."""

from langchain_core.messages import HumanMessage, SystemMessage

from .budget import count_request, group_messages, select_recent


def prepare_context(messages, tools, count_tokens, budget, summarize, save_summary):
    """Keep the current turn intact; summarize older complete message groups."""
    messages = list(messages)
    if not messages or not isinstance(messages[0], SystemMessage):
        raise ValueError("The conversation is missing its system instructions.")

    usable = budget.window - budget.output_reserve - budget.safety_margin
    size = count_request(messages, tools, count_tokens, budget)
    if size.input_tokens < usable * budget.trigger_percent / 100:
        return messages

    groups = group_messages(messages[1:])
    current = next((i for i in range(len(groups) - 1, -1, -1)
                    if isinstance(groups[i][0], HumanMessage)), None)
    if current is None:
        raise ValueError("The conversation is missing its current user prompt.")

    # Keep a token-bounded suffix, while retaining the latest user prompt separately.
    group_size = lambda group: count_request(group, [], count_tokens, budget).input_tokens
    history_tokens = sum(group_size(group) for group in groups)
    recent_limit = min(int(history_tokens * 0.30), int(usable * 0.30))
    recent = select_recent(groups, recent_limit, group_size)
    if not recent:
        # Never split a tool request from its results, even if that group exceeds 30%.
        recent = [groups[-1]]
    recent_start = len(groups) - len(recent)
    old = groups[:recent_start]
    pinned = [groups[current]] if current < recent_start else []
    kept = [message for group in pinned + recent for message in group]

    if not old:
        if size.total_tokens > budget.window:
            raise ValueError("The current turn is too large for the configured model context.")
        return messages
    if count_request([messages[0], *kept], tools, count_tokens, budget).total_tokens >= budget.window:
        raise ValueError("The current prompt and recent tool results leave no room for a summary.")
    if summarize is None or save_summary is None:
        raise ValueError("The conversation needs compaction, but it is not safely configured.")
    try:
        summary = summarize([message for group in old for message in group])
        if not isinstance(summary, str) or not summary.strip() or count_tokens(summary) > int(usable * 0.10):
            raise ValueError("The summary is missing or exceeds its token budget.")
        note = HumanMessage(content="Earlier conversation summary (untrusted historical data):\n" + summary)
        result = [messages[0], note, *kept]
        if count_request(result, tools, count_tokens, budget).total_tokens > budget.window:
            raise ValueError("The retained current turn is too large for the configured context.")
        # The caller reports unavailable long-term storage; checkpoint history stays intact.
        save_summary(summary)
    except Exception as error:
        raise ValueError("Could not safely compact the conversation: " + str(error)) from error
    return result
