"""The check graph node."""

import json
import time
from langchain_core.messages import HumanMessage, SystemMessage
from ..runtime.sanity import check_prompt


def make_check(prepare_model_context, INSTRUCTIONS, ORIGINAL_INSTRUCTIONS, ACTIVE_TIME_LIMIT):
    def check(state):
        try:
            prompt = check_prompt(state["prompt"])
            if state.get("pending_calls"):
                raise ValueError("The previous turn has unfinished tool calls; start a new conversation.")
            messages = list(state.get("messages", []))
            if not messages:
                messages.append(SystemMessage(content=INSTRUCTIONS))
            elif isinstance(messages[0], SystemMessage) and (messages[0].content.startswith(ORIGINAL_INSTRUCTIONS) or
                    "Privacy placeholders represent unavailable values" in messages[0].content):
                # Refresh our old instruction while preserving the rest of the conversation.
                messages[0] = messages[0].model_copy(update={"content": INSTRUCTIONS})
            messages.append(HumanMessage(content=prompt))
            history = [message.model_dump(mode="json") for message in messages]
            # Retained checkpoint history needs a separate ceiling from the model's input budget.
            history_limit = 10000000 if prepare_model_context is not None else 200000
            if len(json.dumps(history, ensure_ascii=False, default=str).encode("utf-8")) > history_limit:
                raise ValueError("Conversation history is too large; start a new conversation.")
            return {"prompt": prompt, "messages": messages, "error": "", "answer": "", "tool_calls": [],
                    "model_count": 0, "tool_count": 0, "pending_calls": [],
                    "deadline": time.time() + ACTIVE_TIME_LIMIT, "progress": {}, "stopped": False,
                    "loop_review": False, "loop_alerts": 0, "loop_window_start": 0,
                    "blocked_commands": {}, "retry_approved_call": None}
        except (KeyError, AttributeError, ValueError) as error:
            return {"error": str(error) or "Please enter a prompt."}
    return check
