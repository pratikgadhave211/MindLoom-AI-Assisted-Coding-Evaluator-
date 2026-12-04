"""Guard read-only evidence tools and expert questions before use."""

import json
from langchain_core.tools import tool

from ...safety.tool_policy import check_tool_call
from ...runtime.progress_monitor import record_failure


@tool
def ask_expert(expert: str, question: str) -> str:
    """Ask code, collaboration, or verification for an evidence-based perspective."""
    return 'Question queued.'


def run_checked(call, tools, input_checker, output_checker, progress):
    """Validate and check a call and its result; never return unchecked evidence."""
    decision = check_tool_call(call, input_checker, tools)
    if decision['decision'] != 'allow':
        result = {'status': 'error', 'result': decision['reason']}
        return result, record_failure(progress, call, result)
    try:
        selected = next(item for item in tools if item.name == call['name'])
        value = selected.invoke(call['args'])
        checked = output_checker(call['name'], json.dumps(value, ensure_ascii=False, default=str))
        if checked.get('status') != 'allowed':
            result = {'status': 'error', 'result': 'Tool output was withheld by the safety check.'}
        else:
            result = {'status': 'completed', 'result': checked['content']}
    except Exception:
        result = {'status': 'error', 'result': 'The evidence tool could not complete.'}
    return result, record_failure(progress, call, result)
