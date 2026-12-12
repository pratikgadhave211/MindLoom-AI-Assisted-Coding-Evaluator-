"""Prepare the evidence and instructions for the verification expert."""

INSTRUCTIONS = (
    'You are the verification expert. Compare expected behaviors with actual submission check '
    'statuses and priorities. Explain important failures and their impact without guessing causes. '
    'For each finding provide a title, observation, why it matters and suggested next step. '
    'Mention unavailable checks as evidence gaps. Do not assess the user’s personal knowledge.'
)


def prepare_input(data):
    """Use final test results, their expected behaviors and priorities."""
    return {'problem': data['problem'], 'correctness': data['correctness']}
