"""Replay the saved evaluation batch without modifying its submission."""
import json
import logging
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.postgres import PostgresSaver

from coding_agent.config import load_config
from coding_agent.evaluation.council import code_reviewer, collaboration_agent, verification_agent
from coding_agent.evaluation.council.batch_graph import review_batches
from coding_agent.evaluation.council.generator import configured_report
from coding_agent.evaluation.council.run import COUNCIL_MODEL, COUNCIL_TOKENIZER, EXPERT_MAX_TOKENS, load_prompts
from coding_agent.runtime.jev import check_response_safety
from coding_agent.runtime.model import make_text_model
from coding_agent.safety.response_guardrail import check_response


def main():
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger('coding_agent.evaluation.council.batch_graph').setLevel(logging.INFO)
    logging.getLogger('coding_agent.evaluation.council.generator').setLevel(logging.INFO)
    config = load_config()
    submission_id = 'c1f85b8b-4b5d-4b3c-9d4d-0f95558fe927'
    print('Loading saved batch...', flush=True)
    with PostgresSaver.from_conn_string(config.checkpoint_database_url) as memory:
        checkpoint = memory.get_tuple({'configurable': {'thread_id': 'evaluation:batch:' + submission_id}})
        if not checkpoint:
            raise ValueError('Saved evaluation checkpoint not found.')
        state = checkpoint.checkpoint['channel_values']
        events = state.get('batch', []) + state.get('remaining', [])
    if not events:
        raise ValueError('Saved batch is empty.')
    with psycopg.connect(config.checkpoint_database_url, row_factory=dict_row) as db:
        previous = db.execute('SELECT report FROM submissions WHERE id=%s', (submission_id,)).fetchone()['report']
    challenge = Path(__file__).resolve().parents[1] / 'challenges' / 'flaskr-secure-search'
    problem = (challenge / 'question.md').read_text(encoding='utf-8')
    rubric = {'criteria': json.loads((challenge / 'rubric.json').read_text(encoding='utf-8')),
              'reference_patch': (challenge / 'reference' / 'reference.patch').read_text(encoding='utf-8')}
    prompts = load_prompts()
    tokenizer = Tokenizer.from_file(hf_hub_download(COUNCIL_TOKENIZER, 'tokenizer.json', local_files_only=True))
    model = make_text_model(config, for_report=True, timeout_seconds=60, model_name=COUNCIL_MODEL).bind(max_tokens=EXPERT_MAX_TOKENS)
    modules = {'code': code_reviewer, 'collaboration': collaboration_agent, 'verification': verification_agent}

    def expert(role, phase, data):
        module = modules[role]
        instruction = '\n\n'.join((prompts['shared'], module.INSTRUCTIONS, 'Review this batch independently.'))
        response = model.invoke([SystemMessage(content=instruction),
                                 HumanMessage(content=json.dumps(module.prepare_input(data), ensure_ascii=False))])
        checked = check_response(response.text, [], lambda value: check_response_safety(value, config.jev_api_key, policy=role),
                                 verify_action_claims=False, mask_sensitive=False)
        if checked.get('status') != 'allowed':
            raise ValueError('Expert output guardrail did not approve the response.')
        print(f'\nEXPERT {role}:\n{checked["content"]}', flush=True)
        return checked['content']

    started = time.monotonic()
    correctness = previous['correctness']
    print(f'Replaying {len(events)} saved events. Workspace file context is unavailable.', flush=True)
    review = review_batches(problem, rubric, events, lambda text: len(tokenizer.encode(text).ids), expert, None,
                            correctness={key: correctness.get(key) for key in ('status', 'passed', 'total', 'behaviors')},
                            statistics=previous['statistics'], workspace={})
    print('\nBLACKBOARD:\n' + json.dumps(review['blackboard'], ensure_ascii=False, indent=2), flush=True)
    print(f'Council status: {review["status"]}; seconds: {time.monotonic() - started:.2f}', flush=True)
    if not review['blackboard']:
        print('Report unavailable: no expert findings.', flush=True)
        return
    review['summary']['evidence_gaps'].append('Workspace file context was unavailable for this replay.')
    print('Generating report...', flush=True)
    report, _ = configured_report(config, problem, correctness, previous['statistics'], previous['changed_files'], review)
    print('\nREPORT:\n' + json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    print(f'Total seconds: {time.monotonic() - started:.2f}', flush=True)


if __name__ == '__main__':
    main()
