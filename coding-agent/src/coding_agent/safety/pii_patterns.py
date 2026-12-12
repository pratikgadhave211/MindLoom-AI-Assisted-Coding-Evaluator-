"""Deterministic patterns for common email addresses and API keys."""

import re

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SECRET = re.compile(r"\b(?:(?:sk-or-v1-|sk-proj-|lsv2_|gsk_|nvapi-|apikey_|ghp_|gho_|github_pat_)[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16})(?![A-Za-z0-9_-])")


def find_patterns(text):
    matches = []
    for label, pattern in (("EMAIL", EMAIL), ("SECRET", SECRET)):
        for match in pattern.finditer(text):
            matches.append({"start": match.start(), "end": match.end(), "label": label})
    return matches
