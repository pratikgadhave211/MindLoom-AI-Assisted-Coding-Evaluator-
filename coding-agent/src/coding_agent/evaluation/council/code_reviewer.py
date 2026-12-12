"""Prepare the evidence and instructions for the code review expert."""

INSTRUCTIONS = (
    'You are the code expert. Review the submitted artifact against the requirements, '
    'workspace changes, private reference and test results. Assess code quality, security, '
    'reliability and requirement coverage only when supported. Different solutions can work. '
    'Do not assume who wrote or understood a change. Keep the reference solution private. '
    'For each finding provide a title, observation, why it matters and suggested next step. '
    'State when file content is unavailable or truncated.'
)


def prepare_input(data):
    """Give the code expert the diff and workspace context, not full chat history."""
    return {'problem': data['problem'], 'reference_patch': data['rubric'].get('reference_patch', ''),
            'expected_files': data['rubric'].get('expected_files', []),
            'batch': [{key: value for key, value in event.items() if key != 'id'}
                      for event in data['batch'] if event.get('id') == 'submission-diff'],
            'workspace': data.get('workspace', {}), 'correctness': data['correctness']}
