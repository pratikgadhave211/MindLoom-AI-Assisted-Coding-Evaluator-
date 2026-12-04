"""Publish durable jobs and promote old waiting submissions."""
import logging
import time

import psycopg
from psycopg.rows import dict_row

from ..config import load_config
from .publisher import connect, publish

log = logging.getLogger(__name__)
AGING_MINUTES = 5


def dispatch_once(database_url, channel):
    with psycopg.connect(database_url, row_factory=dict_row) as db:
        with db.transaction():
            # Only one dispatcher promotes each job, even with multiple replicas.
            rows = db.execute("""UPDATE submissions SET aged_at = now()
                WHERE id IN (SELECT id FROM submissions
                    WHERE status = 'queued' AND queue_generation = 0 AND aged_at IS NULL
                    AND queued_at < now() - (%s * interval '1 minute')
                    FOR UPDATE SKIP LOCKED)
                RETURNING id, queue_generation""", (AGING_MINUTES,)).fetchall()
            for row in rows:
                db.execute('INSERT INTO evaluation_outbox (submission_id, generation, priority) VALUES (%s, %s, 2)',
                           (row['id'], row['queue_generation']))
        with db.transaction():
            row = db.execute('''SELECT * FROM evaluation_outbox WHERE available_at <= now()
                ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1''').fetchone()
            if not row:
                return False
            publish(channel, row['submission_id'], row['generation'], row['priority'])
            db.execute('DELETE FROM evaluation_outbox WHERE id = %s', (row['id'],))
            return True


def main():
    config = load_config()
    while True:
        try:
            connection, channel = connect()
            try:
                while True:
                    if not dispatch_once(config.checkpoint_database_url, channel):
                        connection.process_data_events()
                        time.sleep(1)
            finally:
                if connection.is_open:
                    connection.close()
        except Exception:
            log.exception('Evaluation dispatcher failed; retrying')
            time.sleep(5)


if __name__ == '__main__':
    main()
