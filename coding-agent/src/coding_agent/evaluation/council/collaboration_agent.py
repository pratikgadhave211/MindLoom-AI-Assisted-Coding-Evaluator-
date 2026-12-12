"""Prepare conversation evidence and instructions for the AI collaboration expert."""

import json

INSTRUCTIONS = (
    'You are the AI collaboration expert evaluating the user, not the code. '
    'Use only the problem statement, user prompts, and agent responses provided. '
    'Write a cohesive assessment of about 15 to 20 lines for the report generator. '
    'Discuss the technical knowledge the user demonstrated, how they approached the problem, '
    'the clarity of their prompts, and how they guided or redirected the agent. '
    'Give findings with a title, observation, why it matters and practical suggestion. '
    'Give specific examples of strengths and practical improvements from the conversation. '
    'Separate the user’s actions and reasoning from the agent’s responses. '
    'Do not infer understanding or actions that are not recorded; state when evidence is insufficient. '
    'Do not assess test results or claim the solution works without supporting evidence.'
)


def prepare_input(data):
    """Keep only user prompts and agent responses in their recorded order."""
    events = []
    for event in data['batch']:
        try:
            details = json.loads(event.get('text', ''))
        except (ValueError, TypeError):
            continue
        if isinstance(details, dict) and details.get('type') in ('prompt', 'answer', 'progress_update'):
            events.append({key: value for key, value in dict(event, text=json.dumps(details, ensure_ascii=False)).items() if key != 'id'})
    return {'problem': data['problem'], 'batch': events}
