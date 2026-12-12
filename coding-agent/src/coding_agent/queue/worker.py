"""Run queued evaluations one at a time."""
import json
import logging
import time

import psycopg
from psycopg.rows import dict_row

from ..config import load_config
from ..evaluation.submission_tests import cleanup_submission
from ..evaluation.submissions import evaluate_submission
from .publisher import QUEUE, connect

log = logging.getLogger(__name__)
MAX_RETRIES = 2


def process(config, message):
    submission_id = message['submission_id']
    generation = int(message['generation'])
    with psycopg.connect(config.checkpoint_database_url, autocommit=True, row_factory=dict_row) as db:
        # A session lock is released by PostgreSQL if the worker dies.
        locked = db.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked',
                            (submission_id,)).fetchone()['locked']
        if not locked:
            return
        try:
            row = db.execute('SELECT * FROM submissions WHERE id = %s', (submission_id,)).fetchone()
            if not row or row['queue_generation'] != generation or row['status'] not in ('queued', 'retrying', 'testing', 'reviewing'):
                return
            if row['status'] in ('testing', 'reviewing'):
                cleanup_submission(submission_id)
            try:
                evaluate_submission(config, row['attempt_id'], submission_id, row['snapshot'],
                                    row['evidence_revision'], row['chat_revision'], row['evidence_incomplete'],
                                    raise_errors=True)
            except (psycopg.OperationalError, TimeoutError, ConnectionError):
                log.exception('Evaluation failed for %s', submission_id)
                with db.transaction():
                    if generation < MAX_RETRIES:
                        next_generation = generation + 1
                        db.execute("UPDATE submissions SET status = 'retrying', queue_generation = %s, queued_at = now() WHERE id = %s",
                                   (next_generation, submission_id))
                        db.execute('''INSERT INTO evaluation_outbox (submission_id, generation, priority, available_at)
                            VALUES (%s, %s, 2, now() + interval '30 seconds')''', (submission_id, next_generation))
                    else:
                        db.execute("UPDATE submissions SET status = 'failed' WHERE id = %s", (submission_id,))
            except Exception:
                log.exception('Evaluation failed permanently for %s', submission_id)
                db.execute("UPDATE submissions SET status = 'failed' WHERE id = %s", (submission_id,))
        finally:
            db.execute('SELECT pg_advisory_unlock(hashtextextended(%s, 0))', (submission_id,))


def main():
    # Show council stage logs without enabling verbose third-party INFO logs.
    logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(name)s %(message)s')
    logging.getLogger('coding_agent.evaluation.council').setLevel(logging.INFO)
    config = load_config()
    while True:
        try:
            connection, channel = connect()
            channel.basic_qos(prefetch_count=1)

            def receive(channel, method, properties, body):
                try:
                    message = json.loads(body)
                    process(config, message)
                    channel.basic_ack(method.delivery_tag)
                except (ValueError, KeyError, TypeError):
                    log.exception('Invalid evaluation message')
                    channel.basic_reject(method.delivery_tag, requeue=False)
                except Exception:
                    log.exception('Worker could not process evaluation; retrying')
                    channel.basic_nack(method.delivery_tag, requeue=True)
                    time.sleep(5)

            channel.basic_consume(queue=QUEUE, on_message_callback=receive)
            channel.start_consuming()
        except Exception:
            log.exception('Evaluation worker disconnected; reconnecting')
            time.sleep(5)


if __name__ == '__main__':
    main()
