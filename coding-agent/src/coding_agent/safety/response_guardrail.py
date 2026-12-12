"""Protect user-facing model messages before publishing or saving them."""

import re
from pathlib import Path

from nemoguardrails import LLMRails, RailsConfig

from .privacy import RESERVED, protect_prompt, redact_secrets

WITHHELD = "Response withheld because the safety check could not approve it."
# Provisional; evaluate against labeled response examples before relying on it.
RISK_THRESHOLD = 0.55


def check_response(text, tool_calls, jev_checker, verify_action_claims=True, scan_pii=True, mask_sensitive=True):
    """Mask detected sensitive values and assess the response with NeMo and Jev."""
    if not text:
        return {"status": "allowed", "content": ""}
    if jev_checker is None or not isinstance(text, str):
        return {"status": "unavailable", "content": WITHHELD}
    try:
        if mask_sensitive:
            text = RESERVED.sub("[REDACTED]", text)
            protected = protect_prompt(text)[0] if scan_pii else redact_secrets(text)
        else:
            protected = text
        config = RailsConfig.from_path(str(Path(__file__).resolve().parents[3] / "guardrails"))
        config.rails.input.flows = [config.custom_data["response_output_flow"]]
        rails = LLMRails(config)

        def check_response_jev(context=None):
            """Only protected text is sent to Jev."""
            return jev_checker((context or {}).get("user_message", ""))

        rails.register_action(check_response_jev, name="check_response_jev")
        result = rails.generate(messages=[{"role": "user", "content": protected}], options={
            "rails": {"input": True, "output": False, "dialog": False},
            "output_vars": ["response_result"],
        })
        score = (result.output_data or {}).get("response_result")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
            return {"status": "unavailable", "content": WITHHELD}
        if score > RISK_THRESHOLD:
            return {"status": "blocked", "content": WITHHELD}

        # Only a recorded successful run_tests is accepted as test evidence.
        if verify_action_claims and re.search(r"\b(?:all\s+)?tests?\s+(?:have\s+)?passed\b", protected, re.IGNORECASE):
            tests = [call for call in tool_calls if call.get("name") == "run_tests"]
            if not tests or tests[-1].get("status") != "completed" or tests[-1].get("exit_code") != 0:
                protected += "\n\nNote: The reported test pass is not verified by a successful recorded test run."
        if verify_action_claims and re.search(r"\b(?:I|we)\s+(?:have\s+)?(?:edited|modified|changed)\b", protected, re.IGNORECASE):
            edits = [call for call in tool_calls if call.get("name") == "edit_file" and call.get("status") == "completed"]
            if not edits:
                protected += "\n\nNote: No successful edit_file call was recorded for this turn; verify the workspace changes."
        return {"status": "allowed", "content": protected}
    except Exception:
        return {"status": "unavailable", "content": WITHHELD}
