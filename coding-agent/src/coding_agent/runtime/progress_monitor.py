"""Recognize repeated tool outcomes without retaining tool arguments or output."""

import hashlib
import json


def call_signature(call):
    """Identify a proposed call without storing its potentially sensitive arguments."""
    data = json.dumps([call.get("name"), call.get("args")], sort_keys=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def command_failures(call, calls):
    """Count executed failures since the last confirmed edit or successful retry."""
    if call.get('name') != 'run_command':
        return 0
    signature = call_signature(call)
    count = 0
    for item in reversed(calls):
        if item.get('name') == 'edit_file' and item.get('status') == 'completed':
            break
        if call_signature(item) != signature:
            continue
        if item.get('timed_out'):
            break
        exit_code = item.get('exit_code')
        if exit_code == 0:
            break
        if isinstance(exit_code, int):
            count += 1
    return count


def repeated_outcome(call, calls):
    """Recognize the same unchanged result across a short window, including cycles."""
    name = call.get('name')
    read_only = name in ('list_files', 'read_file', 'search_files', 'search_memory')
    matching = []
    for item in reversed(calls[-12:]):
        if item.get('name') == 'edit_file' and item.get('status') == 'completed':
            break
        if call_signature(item) != call_signature(call):
            continue
        if item.get('status') != 'error' and not (read_only and item.get('status') == 'completed'):
            continue
        # The prior monitor can append guidance; that is not part of the tool's result.
        result = str(item.get('result', '')).split('\n\nThis same action produced', 1)[0]
        matching.append((item.get('status'), result))
    return len(matching) >= 3 and matching[0] == matching[1] == matching[2]


def record_failure(previous, call, result):
    """Count repeated errors and identical read-only results, not repeated edits."""
    read_only = call.get("name") in ("read_file", "list_files", "search_files", "get_overview",
                                     "get_turn", "get_event_context", "compare_file", "get_test_results")
    if result.get("status") != "error" and not (read_only and result.get("status") == "completed"):
        return {}
    data = json.dumps([call.get("name"), call.get("args"), result.get("status"), result.get("result")], sort_keys=True, default=str)
    signature = hashlib.sha256(data.encode("utf-8")).hexdigest()
    count = previous.get("count", 0) + 1 if previous.get("signature") == signature else 1
    return {"signature": signature, "call_signature": call_signature(call), "count": count}


def feedback(progress, model_count):
    """Suggest a different approach after repeated failures, without making a model call."""
    if model_count >= 5 and progress.get("count", 0) >= 3:
        return f"This same action produced the same result {progress['count']} times. Inspect the workspace or try a different approach."
    return ""


def stopped_message(reason, calls):
    """Summarize recorded activity without claiming the workspace is unchanged."""
    edits = sum(1 for call in calls if call.get("name") == "edit_file" and call.get("status") == "completed")
    tests = [call for call in calls if call.get("name") == "run_tests"]
    if not tests:
        test_status = "No test run was recorded."
    elif tests[-1].get("exit_code") == 0:
        test_status = "The latest recorded test run passed."
    elif tests[-1].get("exit_code") is not None:
        test_status = "The latest recorded test run failed."
    else:
        test_status = "The latest test result is unknown."
    return f"{reason} The task may be incomplete. Recorded successful edits: {edits}. {test_status} Interrupted commands may have unknown effects."
