"""Classify proposed tool calls before they run."""

from pathlib import PurePosixPath, PureWindowsPath

from ..tools import validate_tool_call


def check_tool_call(call, risk_checker=None, available_tools=None):
    """Return an allow, approval, or block decision with a short reason."""
    try:
        validated = validate_tool_call(call, available_tools)
    except ValueError as error:
        return {"decision": "block", "reason": str(error)}
    except (TypeError, AttributeError):
        return {"decision": "block", "reason": "Unknown tool or invalid arguments."}
    args = validated["args"]
    if "path" in args:
        path = args["path"]
        for parsed in (PurePosixPath(path), PureWindowsPath(path)):
            if parsed.is_absolute() or parsed.drive or ".." in parsed.parts:
                return {"decision": "block", "reason": "Path must remain inside the workspace."}
    needs_approval = validated["name"] in ("run_command", "run_tests", "set_env_secret")
    if risk_checker is not None:
        try:
            risk = risk_checker(validated)
            score = risk.get("score")
            if risk.get("status") != "checked" or isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
                return {"decision": "approval", "reason": "Tool safety check unavailable; review this action."}
            if score > 0.55:
                return {"decision": "approval", "reason": "Tool safety check flagged this action for review."}
        except Exception:
            return {"decision": "approval", "reason": "Tool safety check unavailable; review this action."}
    if needs_approval:
        return {"decision": "approval", "reason": "This action needs your approval."}
    return {"decision": "allow", "reason": "Tool call passed the input checks."}
    
