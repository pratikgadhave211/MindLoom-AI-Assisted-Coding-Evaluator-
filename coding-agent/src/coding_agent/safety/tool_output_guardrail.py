"""Protect tool results before they enter the model's conversation."""

from pathlib import Path

from nemoguardrails import LLMRails, RailsConfig

from .privacy import RESERVED, protect_prompt, redact_secrets

MAX_OUTPUT = 12000
# Provisional threshold: calibrate against a labeled tool-output dataset.
RISK_THRESHOLD = 0.55
WITHHELD = "Tool result withheld: the output safety check could not approve it."


def check_tool_output(name, output, jev_checker, scan_pii=True):
    """Mask, limit, and assess a result; never return unchecked raw content."""
    if jev_checker is None or not isinstance(output, str):
        return {"status": "unavailable", "content": WITHHELD}
    try:
        # Scan everything retained; the omitted middle is never sent onward.
        if len(output) > MAX_OUTPUT:
            output = output[:MAX_OUTPUT // 2] + "\n[Tool output truncated]\n" + output[-MAX_OUTPUT // 2:]
        output = RESERVED.sub("[REDACTED]", output)
        protected = protect_prompt(output)[0] if scan_pii else redact_secrets(output)
        config = RailsConfig.from_path(str(Path(__file__).resolve().parents[3] / "guardrails"))
        config.rails.input.flows = [config.custom_data["tool_output_flow"]]
        rails = LLMRails(config)

        def check_tool_output_jev(context=None):
            """Send only protected output to Jev."""
            return jev_checker((context or {}).get("user_message", ""))

        rails.register_action(check_tool_output_jev, name="check_tool_output_jev")
        response = rails.generate(messages=[{"role": "user", "content": f"Tool: {name}\nResult:\n{protected}"}], options={
            "rails": {"input": True, "output": False, "dialog": False},
            "output_vars": ["output_result"],
        })
        score = (response.output_data or {}).get("output_result")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
            return {"status": "unavailable", "content": WITHHELD}
        if score > RISK_THRESHOLD:
            return {"status": "blocked", "content": WITHHELD}
        return {"status": "allowed", "content": protected}
    except Exception:
        return {"status": "unavailable", "content": WITHHELD}
