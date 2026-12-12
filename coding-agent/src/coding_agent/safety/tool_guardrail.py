"""Assess sanitized tool calls through the NeMo tool-check flow."""

import json
from pathlib import Path

from nemoguardrails import LLMRails, RailsConfig

from .privacy import RESERVED, protect_prompt, redact_secrets


def check_tool_risk(call, user_prompt, jev_checker, scan_pii=True):
    """Mask detectable secrets, then ask the configured Jev action about the call."""
    if jev_checker is None:
        return {"status": "unavailable", "score": None}
    # Existing placeholders are labels, not recoverable values; don't send them as real secrets.
    text = json.dumps({"request": user_prompt, "tool": call["name"], "args": call["args"]}, ensure_ascii=False)
    text = RESERVED.sub("[REDACTED]", text)
    protected = protect_prompt(text)[0] if scan_pii else redact_secrets(text)
    config = RailsConfig.from_path(str(Path(__file__).resolve().parents[3] / "guardrails"))
    # Select the separate tool flow without running it on normal user prompts.
    config.rails.input.flows = [config.custom_data["tool_input_flow"]]
    rails = LLMRails(config)

    def check_tool_jev(context=None):
        """Return only the Jev score; errors are handled by the tool policy."""
        return jev_checker((context or {}).get("user_message", ""))

    rails.register_action(check_tool_jev, name="check_tool_jev")
    result = rails.generate(messages=[{"role": "user", "content": protected}], options={
        "rails": {"input": True, "output": False, "dialog": False},
        "output_vars": ["tool_result"],
    })
    score = (result.output_data or {}).get("tool_result")
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
        return {"status": "unavailable", "score": None}
    return {"status": "checked", "score": score}
