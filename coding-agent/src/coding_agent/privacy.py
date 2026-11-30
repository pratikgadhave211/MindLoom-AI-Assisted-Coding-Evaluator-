"""Protect new prompts before persistence or external processing."""

import re
import threading
import time

from .pii_model import find_entities
from .pii_patterns import find_patterns

RESERVED = re.compile(r"\[(?:SECRET|PERSON|EMAIL|PHONE|ADDRESS|SENSITIVE)_\d+\]", re.IGNORECASE)


class SecretStore:
    def __init__(self):
        self._attempts = {}
        self._lock = threading.Lock()

    def store(self, attempt, value):
        with self._lock:
            now = time.monotonic()
            entry = self._attempts.get(attempt)
            if entry and entry["expires"] <= now:
                entry["timer"].cancel()
                del self._attempts[attempt]
                entry = None
            if not entry:
                entry = {"expires": now + 3600, "values": {}}
                timer = threading.Timer(3600, self._expire, args=(attempt, entry))
                timer.daemon = True
                entry["timer"] = timer
                self._attempts[attempt] = entry
                timer.start()
            for token, existing in entry["values"].items():
                if existing == value:
                    return token
            token = f"[SECRET_{len(entry['values']) + 1}]"
            entry["values"][token] = value
            return token
     
    def _expire(self, attempt, expected):
        with self._lock:
            if self._attempts.get(attempt) is expected:
                del self._attempts[attempt]

    def resolve(self, attempt, token):
        with self._lock:
            entry = self._attempts.get(attempt)
            if not entry or entry["expires"] <= time.monotonic():
                self._attempts.pop(attempt, None)
                return None
            return entry["values"].get(token)
    
    def clear(self, attempt):
        with self._lock:
            entry = self._attempts.pop(attempt, None)
            if entry:
                entry["timer"].cancel()
         

def protect_prompt(text, attempt, store, detector=None):
    if RESERVED.search(text):
        raise ValueError("Prompt contains a reserved privacy placeholder.")
    try:
        detections = find_patterns(text) + (detector or find_entities)(text)
        for item in detections:
            start, end = item["start"], item["end"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
                raise ValueError("Invalid detection span")
        detections.sort(key=lambda item: (item["start"], -item["end"]))
        merged = []
        for item in detections:
            label = item["label"].upper().replace(" ", "_")
            label = {"EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "PHONE"}.get(label, label)
            if label not in {"SECRET", "PERSON", "EMAIL", "PHONE", "ADDRESS"}:
                label = "SENSITIVE"
            if merged and item["start"] < merged[-1]["end"]:
                merged[-1]["end"] = max(merged[-1]["end"], item["end"])
                if label == "SECRET":
                    merged[-1]["label"] = "SECRET"
            else:
                merged.append({"start": item["start"], "end": item["end"], "label": label})
        counts = {}
        pieces = []
        last = 0
        for item in merged:
            label = item["label"]
            value = text[item["start"]:item["end"]]
            if label == "SECRET":
                placeholder = store.store(attempt, value)
            else:
                counts[label] = counts.get(label, 0) + 1
                placeholder = f"[{label}_{counts[label]}]"
            pieces.extend((text[last:item["start"]], placeholder))
            last = item["end"]
        pieces.append(text[last:])
        return "".join(pieces), len(merged)
    except Exception:
        # Never include input text or detector exceptions in an error sent to clients.
        raise RuntimeError("Privacy scan unavailable. The prompt was not sent.") from None
