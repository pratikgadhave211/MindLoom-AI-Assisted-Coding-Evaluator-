"""The check_input_guardrail graph node."""

from ..safety.input_guardrail import RISK_THRESHOLD
from ..runtime.diagnostics import log_event



def make_check_input_guardrail(input_checker):
    def check_input_guardrail(state):
        """Run the NeMo input rail on the protected prompt."""
        if input_checker is None:
            return {"input_guardrail": {"rule_status": "not configured", "jev_status": "not configured", "risk_score": None,
                                        "threshold": RISK_THRESHOLD, "flagged": None}}
        try:
            result = input_checker(state["prompt"])
            log_event("input guardrail", result)
            return {"input_guardrail": result}
        except Exception:
            result = {"rule_status": "unavailable", "jev_status": "unavailable", "risk_score": None,
                      "threshold": RISK_THRESHOLD, "flagged": None}
            log_event("input guardrail", result)
            return {"input_guardrail": result}
    return check_input_guardrail
