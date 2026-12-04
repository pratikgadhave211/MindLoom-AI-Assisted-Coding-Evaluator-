"""Keep only review findings supported by retrieved evidence references."""

import json
from ..submission_evidence import summarize_activity


def prepare_review(state):
    summary = {'observations': [], 'improvements': [], 'unresolved': [], 'evidence_gaps': []}
    known = set(state.get('sources', {}))
    gaps = list(state.get('gaps', []))
    for role, text in state.get('findings', {}).items():
        try:
            text = text.strip()
            if text.startswith('```'):
                text = text.split('\n', 1)[1].rsplit('```', 1)[0]
            value = json.loads(text)
            if not isinstance(value, dict):
                raise ValueError('Invalid finding')
            for group, field in (('observations', 'finding'), ('improvements', 'suggestion')):
                items = value.get(group, [])
                if not isinstance(items, list):
                    raise ValueError('Invalid findings')
                for item in items[:100]:
                    if (isinstance(item, dict) and isinstance(item.get(field), str)
                            and len(item[field]) <= 2000 and isinstance(item.get('evidence_ids'), list)
                            and 0 < len(item['evidence_ids']) <= 50
                            and ('area' not in item or isinstance(item['area'], str))
                            and all(isinstance(ref, str) and ref in known for ref in item['evidence_ids'])):
                        summary[group].append(item)
                    else:
                        gaps.append(f'An unsupported {role} finding was omitted.')
            for group in ('unresolved', 'evidence_gaps'):
                items = value.get(group, [])
                if isinstance(items, list):
                    summary[group].extend(item[:2000] for item in items[:100] if isinstance(item, str))
        except (ValueError, TypeError, IndexError):
            gaps.append(f'The {role} expert did not return a valid review.')
    summary['evidence_gaps'].extend(dict.fromkeys(gaps))
    if not state.get('findings'):
        status = 'unavailable'
    else:
        status = 'partial' if summary['evidence_gaps'] or len(state.get('findings', {})) < 3 else 'ready'
    result = {'status': status, 'summary': summary, 'tool_calls': state.get('tool_count', 0),
              'model_calls': state.get('model_count', 0), 'sources': state.get('sources', {}),
              'usage': summarize_activity(state.get('usage_events', []))['tokens']}
    if status == 'unavailable':
        result['reason'] = 'The Review Council could not produce a supported review.'
    elif status == 'partial':
        result['reason'] = 'Some evidence or expert feedback was unavailable or could not be verified.'
    return result
