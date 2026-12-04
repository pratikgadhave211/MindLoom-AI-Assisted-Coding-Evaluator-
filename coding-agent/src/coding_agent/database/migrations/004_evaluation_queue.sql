ALTER TABLE submissions ADD COLUMN IF NOT EXISTS queue_generation integer;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS queued_at timestamptz;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS aged_at timestamptz;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS evidence_revision bigint;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS chat_revision bigint;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS evidence_incomplete boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS evaluation_outbox (
    id bigserial PRIMARY KEY,
    submission_id text NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    generation integer NOT NULL,
    priority integer NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now()
);
