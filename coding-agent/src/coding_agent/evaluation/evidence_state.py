"""References to the evidence frozen at submission time."""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


def capture_checkpoints(memory, chat_ids):
    """Record checkpoint IDs, without copying chat messages into the submission."""
    references = []
    for chat_id in chat_ids:
        saved = memory.get_tuple({'configurable': {'thread_id': chat_id}})
        config = saved.config.get('configurable', {}) if saved else {}
        checkpoint_id = config.get('checkpoint_id')
        references.append({'chat_id': chat_id, 'checkpoint_id': checkpoint_id,
                           'checkpoint_ns': config.get('checkpoint_ns', ''),
                           'status': 'available' if checkpoint_id else 'unavailable'})
    return references


def make_manifest(attempt_id, challenge_id, snapshot, activity_boundary, chat_boundary, checkpoints, initial_snapshot=None, problem=None):
    """Describe where evidence lives; missing versions are not guessed."""
    return {'version': 1, 'attempt_id': attempt_id, 'challenge_id': challenge_id,
            'problem': {'status': 'available' if problem is not None else 'unavailable', 'text': problem},
            'workspace': {'initial': {'status': 'available' if initial_snapshot else 'unavailable', 'reference': initial_snapshot},
                          'submitted': {'status': 'available', 'reference': snapshot}},
            'activity_boundary': activity_boundary, 'chat_boundary': chat_boundary,
            'checkpoints': checkpoints}


def structure_messages(chat_id, checkpoint_id, messages):
    """Prepare checkpoint messages for internal review, preserving tool-call IDs."""
    events = []
    for index, message in enumerate(messages):
        source = {'chat_id': chat_id, 'checkpoint_id': checkpoint_id, 'message_index': index}
        if isinstance(message, HumanMessage):
            events.append({'type': 'user_prompt', 'content': message.content, 'source': source})
        elif isinstance(message, AIMessage):
            events.append({'type': 'model_response', 'content': message.content,
                           'tool_calls': message.tool_calls, 'usage': message.usage_metadata, 'source': source})
        elif isinstance(message, ToolMessage):
            events.append({'type': 'tool_result', 'content': message.content,
                           'tool_call_id': message.tool_call_id, 'source': source})
    return events


def load_checkpoint(memory, reference):
    """Read the captured checkpoint rather than a later conversation state."""
    if reference['status'] != 'available' or not reference.get('checkpoint_id'):
        return None
    options = {'configurable': {'thread_id': reference['chat_id'],
                                'checkpoint_ns': reference['checkpoint_ns'],
                                'checkpoint_id': reference['checkpoint_id']}}
    saved = memory.get_tuple(options)
    if not saved:
        return None
    messages = saved.checkpoint.get('channel_values', {}).get('messages', [])
    return structure_messages(reference['chat_id'], reference['checkpoint_id'], messages)
