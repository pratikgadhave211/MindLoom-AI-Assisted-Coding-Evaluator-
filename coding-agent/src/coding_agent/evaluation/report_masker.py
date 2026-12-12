"""Remove recognizable code and explicit reference-solution details from feedback."""

import re


WITHHELD = '[Implementation detail withheld]'
REFERENCE = re.compile(
    r'\b(?:private\s+)?(?:reference|official|canonical|model|sample)\s+'
    r'(?:solution|implementation|patch|approach|answer)\b', re.IGNORECASE,
)
CODE = re.compile(
    r'```[\s\S]*?```|`[^`\n]+`|\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\([^()\n]*\)'
    r'|\bSELECT\b[^\n;]*\bFROM\b[^\n;]*;?', re.IGNORECASE,
)
GROUPS = ('strengths', 'improvements', 'technical_feedback', 'ai_collaboration_feedback',
          'verification_feedback', 'next_steps')


def mask_text(text):
    """Keep normal feedback; withhold explicit reference details and code."""
    if REFERENCE.search(text):
        return WITHHELD
    return CODE.sub(WITHHELD, text)


def mask_report(report):
    """Mask report text only; preserve evidence IDs and the original input."""
    result = dict(report)
    changed = False
    overview = mask_text(report.get('overview', ''))
    changed = overview != report.get('overview', '')
    result['overview'] = overview
    for group in GROUPS:
        result[group] = []
        for item in report.get(group, []):
            item = dict(item)
            for key in ('title', 'explanation'):
                original = item.get(key, '')
                item[key] = mask_text(original)
                changed = changed or item[key] != original
            result[group].append(item)
    result['evidence_gaps'] = [mask_text(gap) for gap in report.get('evidence_gaps', [])]
    changed = changed or result['evidence_gaps'] != report.get('evidence_gaps', [])
    return result, changed
