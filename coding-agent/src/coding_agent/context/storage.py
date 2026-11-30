"""PostgreSQL storage for chat-scoped summaries and selected memories."""

from psycopg.types.json import Jsonb
import math

from .capacity import indexing_decision


def create_tables(connection):
    """Run only after pgvector is installed and the database has been backed up."""
    connection.execute('CREATE EXTENSION IF NOT EXISTS vector')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_summaries (
        id bigserial PRIMARY KEY, chat_id text NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
        summary text NOT NULL, source_ids jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_memories (
        id bigserial PRIMARY KEY, chat_id text NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
        text text NOT NULL, kind text NOT NULL CHECK (kind IN ('fact', 'constraint', 'hypothesis')),
        source_ids jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (chat_id, text, kind))''')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_embeddings (
        memory_id bigint PRIMARY KEY REFERENCES context_memories(id) ON DELETE CASCADE,
        embedding vector NOT NULL, model text NOT NULL)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_memory_sources (
        memory_id bigint NOT NULL REFERENCES context_memories(id) ON DELETE CASCADE,
        event_id bigint NOT NULL REFERENCES agent_chat_events(id) ON DELETE RESTRICT,
        PRIMARY KEY (memory_id, event_id))''')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_index_queue (
        memory_id bigint PRIMARY KEY REFERENCES context_memories(id) ON DELETE CASCADE,
        status text NOT NULL DEFAULT 'pending', attempts integer NOT NULL DEFAULT 0,
        lease_until timestamptz, created_at timestamptz NOT NULL DEFAULT now())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS context_worker_state (
        id boolean PRIMARY KEY DEFAULT true CHECK (id), paused boolean NOT NULL DEFAULT false)''')
    connection.execute('INSERT INTO context_worker_state (id) VALUES (true) ON CONFLICT DO NOTHING')


def validate_sources(connection, chat_id, source_ids):
    """Require every cited event to exist in this chat, not merely in the database."""
    if not isinstance(source_ids, list) or not source_ids or len(source_ids) > 10000 or any(type(item) is not int for item in source_ids):
        raise ValueError('A memory must cite valid source events.')
    unique = sorted(set(source_ids))
    rows = connection.execute(
        "SELECT id FROM agent_chat_events WHERE chat_id = %s AND id = ANY(%s) "
        "AND event->>'type' IN ('prompt', 'progress_update', 'tool_finished', 'answer', 'context_source')",
        (chat_id, unique)).fetchall()
    if {row['id'] for row in rows} != set(unique):
        raise ValueError('A cited source does not belong to this chat.')
    return source_ids


def archive_records(connection, chat_id, texts):
    """Store already-protected source text and return actual event IDs."""
    import hashlib

    records = []
    with connection.transaction():
        for text in texts:
            digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
            row = connection.execute("""SELECT id FROM agent_chat_events WHERE chat_id = %s
                AND event->>'type' = 'context_source' AND event->>'digest' = %s LIMIT 1""",
                (chat_id, digest)).fetchone()
            if row is None:
                event = {'type': 'context_source', 'digest': digest, 'message': text}
                row = connection.execute('''INSERT INTO agent_chat_events (chat_id, turn_id, event)
                    VALUES (%s, 'context', %s) RETURNING id''', (chat_id, Jsonb(event))).fetchone()
            records.append({'id': row['id'], 'text': text})
    return records


def save_summary(connection, chat_id, summary, source_ids):
    """Save the summary and its checked sources in one database transaction."""
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError('A summary cannot be empty.')
    with connection.transaction():
        source_ids = validate_sources(connection, chat_id, source_ids)
        row = connection.execute(
            'INSERT INTO context_summaries (chat_id, summary, source_ids) VALUES (%s, %s, %s) RETURNING id',
            (chat_id, summary, Jsonb(source_ids))).fetchone()
    return row['id']


def find_summary(connection, chat_id, source_ids):
    """Reuse a durable summary only for the same chat and exact source set."""
    row = connection.execute('''SELECT summary FROM context_summaries
        WHERE chat_id = %s AND source_ids = %s ORDER BY id DESC LIMIT 1''',
        (chat_id, Jsonb(source_ids))).fetchone()
    return row['summary'] if row else None


def save_memory(connection, chat_id, candidate, queue_limit=1000):
    """Save a validated candidate and queue its embedding without duplicating retries."""
    text = candidate.get('text')
    kind = candidate.get('kind')
    if not isinstance(text, str) or not text.strip() or len(text) > 2000 or kind not in ('fact', 'constraint', 'hypothesis'):
        raise ValueError('Invalid memory candidate.')
    with connection.transaction():
        # Serialize admission so concurrent turns cannot overfill the queue.
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('mindloom-context-queue'))")
        sources = sorted(set(validate_sources(connection, chat_id, candidate.get('source_ids'))))
        existing = connection.execute(
            'SELECT id, source_ids FROM context_memories WHERE chat_id = %s AND text = %s AND kind = %s',
            (chat_id, text, kind)).fetchone()
        if existing:
            # A repeated finding can cite additional evidence from the same chat.
            combined = sorted(set(existing['source_ids']) | set(sources))
            if combined != existing['source_ids']:
                connection.execute('UPDATE context_memories SET source_ids = %s WHERE id = %s',
                                   (Jsonb(combined), existing['id']))
            for source in sources:
                connection.execute('INSERT INTO context_memory_sources (memory_id, event_id) VALUES (%s, %s) ON CONFLICT DO NOTHING',
                                   (existing['id'], source))
            return existing['id']
        count = connection.execute('SELECT count(*) AS count FROM context_index_queue').fetchone()['count']
        if count >= queue_limit:
            raise ValueError('Memory indexing queue is full.')
        row = connection.execute(
            'INSERT INTO context_memories (chat_id, text, kind, source_ids) VALUES (%s, %s, %s, %s) RETURNING id',
            (chat_id, text, kind, Jsonb(sources))).fetchone()
        for source in sources:
            connection.execute('INSERT INTO context_memory_sources (memory_id, event_id) VALUES (%s, %s)',
                               (row['id'], source))
        connection.execute('INSERT INTO context_index_queue (memory_id) VALUES (%s)', (row['id'],))
    return row['id']  


def vector_text(embedding):
    """Accept only finite numeric vectors; never interpolate arbitrary SQL."""
    if not isinstance(embedding, (tuple, list)) or not 1 <= len(embedding) <= 4096:
        raise ValueError('Invalid embedding.')
    if any(type(value) not in (float, int) or not math.isfinite(value) for value in embedding):
        raise ValueError('Invalid embedding.')
    return '[' + ','.join(str(value) for value in embedding) + ']'


def memory_storage_bytes(connection):
    """Count context relations including their indexes and TOAST storage."""
    row = connection.execute('''SELECT sum(pg_total_relation_size(name::regclass)) AS bytes
        FROM unnest(ARRAY['context_memories', 'context_memory_sources', 'context_embeddings',
                          'context_index_queue', 'context_summaries', 'context_worker_state']) AS name''').fetchone()
    return int(row['bytes'])


def search_memory(connection, chat_id, query, embedding=None, model=None, limit=5):
    """Search only the server-selected chat; the model cannot select a scope."""
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise ValueError('Memory query must contain 1 to 500 characters.')
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('Invalid memory result limit.')
    if embedding is not None:
        if not isinstance(model, str) or not model:
            raise ValueError('The embedding model is required.')
        return connection.execute('''SELECT m.id, m.text, m.kind, m.source_ids
            FROM context_memories m JOIN context_embeddings e ON e.memory_id = m.id
            WHERE m.chat_id = %s AND e.model = %s
            ORDER BY e.embedding <=> %s::vector LIMIT %s''',
            (chat_id, model, vector_text(embedding), limit)).fetchall()
    return connection.execute('''SELECT id, text, kind, source_ids FROM context_memories
        WHERE chat_id = %s AND text ILIKE %s ORDER BY created_at DESC LIMIT %s''',
        (chat_id, '%' + query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%', limit)).fetchall()


def claim_index_job(connection):
    """Lease one queued item; an abandoned lease can be retried after five minutes."""
    with connection.transaction():
        row = connection.execute('''UPDATE context_index_queue SET status = 'working', attempts = attempts + 1,
            lease_until = now() + interval '5 minutes' WHERE memory_id = (
                SELECT memory_id FROM context_index_queue
                WHERE status = 'pending' OR (status = 'working' AND lease_until < now())
                ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING memory_id, attempts''').fetchone()
        if row is None:
            return None
        memory = connection.execute('SELECT id, chat_id, text FROM context_memories WHERE id = %s',
                                    (row['memory_id'],)).fetchone()
        return {**memory, 'attempts': row['attempts']}


def retry_index_job(connection, memory_id, attempts):
    """Release only the lease claimed by this worker, never a later worker's lease."""
    connection.execute('''UPDATE context_index_queue SET status = 'pending', lease_until = NULL
        WHERE memory_id = %s AND status = 'working' AND attempts = %s''', (memory_id, attempts))


def finish_indexing(connection, memory_id, embedding, model, measure, paused=False, attempts=None):
    """Admit an embedding only while measured capacity is within both limits."""
    value = vector_text(embedding)
    if not isinstance(model, str) or not model or len(model) > 200:
        raise ValueError('Invalid embedding model.')
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('mindloom-context-queue'))")
        job = connection.execute('SELECT memory_id, status, attempts FROM context_index_queue WHERE memory_id = %s FOR UPDATE',
                                 (memory_id,)).fetchone()
        if not job:
            return 'missing'
        if attempts is not None and (job['status'] != 'working' or job['attempts'] != attempts):
            return 'stale'
        try:
            total, used, memory_used = measure(connection)
            state = connection.execute('SELECT paused FROM context_worker_state WHERE id = true FOR UPDATE').fetchone()
            if state is None:
                return 'unavailable'
            decision = indexing_decision(total, used, memory_used, len(value.encode('utf-8')) + 4096,
                                         paused or state['paused'])
        except Exception:
            decision = 'unavailable'
        if decision != 'allow':
            connection.execute('UPDATE context_worker_state SET paused = true WHERE id = true')
            return decision
        connection.execute('''INSERT INTO context_embeddings (memory_id, embedding, model) VALUES (%s, %s::vector, %s)
            ON CONFLICT (memory_id) DO UPDATE SET embedding = EXCLUDED.embedding, model = EXCLUDED.model''',
            (memory_id, value, model))
        connection.execute('DELETE FROM context_index_queue WHERE memory_id = %s', (memory_id,))
        connection.execute('UPDATE context_worker_state SET paused = false WHERE id = true')
    return 'ready'
