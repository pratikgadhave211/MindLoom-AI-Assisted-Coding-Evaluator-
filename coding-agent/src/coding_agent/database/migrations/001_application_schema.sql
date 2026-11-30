-- Existing application tables keep their names and stored data.
CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY,
    google_subject text NOT NULL UNIQUE,
    email text NOT NULL,
    display_name text,
    picture_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS challenges (
    id text PRIMARY KEY,
    title text NOT NULL,
    summary text NOT NULL,
    template_key text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The older challenge stays available to existing attempts, but is not listed.
INSERT INTO challenges (id, title, summary, template_key, is_active) VALUES
    ('flaskr-post-authorization', 'Blog post authorization', 'Fix blog post authorization.', 'broken-flaskr-blog', false),
    ('flaskr-secure-search', 'Secure, searchable blog posts', 'Fix post authorization and add searchable, paginated blog posts.', 'flaskr-secure-search', true)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS agent_workspaces (
    thread_id text PRIMARY KEY,
    volume text NOT NULL,
    challenge_id text NOT NULL DEFAULT 'flaskr-post-authorization'
);
ALTER TABLE agent_workspaces ADD COLUMN IF NOT EXISTS challenge_id text NOT NULL DEFAULT 'flaskr-post-authorization';
-- Old attempts remain unassigned until their owner is explicitly chosen.
ALTER TABLE agent_workspaces ADD COLUMN IF NOT EXISTS user_id uuid REFERENCES users(id);
ALTER TABLE agent_workspaces ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE agent_workspaces ADD CONSTRAINT agent_workspaces_challenge_fk
    FOREIGN KEY (challenge_id) REFERENCES challenges(id) NOT VALID;
CREATE INDEX IF NOT EXISTS agent_workspaces_user_created_idx ON agent_workspaces (user_id, created_at);

CREATE TABLE IF NOT EXISTS submissions (
    id text PRIMARY KEY, attempt_id text NOT NULL REFERENCES agent_workspaces(thread_id) ON DELETE CASCADE,
    request_id text NOT NULL, snapshot text, status text NOT NULL, report jsonb,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (attempt_id, request_id)
);
CREATE TABLE IF NOT EXISTS agent_chats (
    id text PRIMARY KEY, attempt_id text NOT NULL REFERENCES agent_workspaces(thread_id) ON DELETE CASCADE,
    title text NOT NULL DEFAULT 'New chat', created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS agent_chat_events (
    id bigserial PRIMARY KEY, chat_id text NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
    turn_id text NOT NULL, event jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_requests (
    request_id text PRIMARY KEY, attempt_id text NOT NULL REFERENCES agent_workspaces(thread_id) ON DELETE CASCADE,
    chat_id text NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
    prompt text NOT NULL, turn_id text NOT NULL, status text NOT NULL
);
ALTER TABLE agent_requests ADD COLUMN IF NOT EXISTS prompt_fingerprint text;
-- New requests must name a chat from the same attempt.
CREATE UNIQUE INDEX IF NOT EXISTS agent_chats_id_attempt_idx ON agent_chats (id, attempt_id);
ALTER TABLE agent_requests ADD CONSTRAINT agent_requests_chat_attempt_fk
    FOREIGN KEY (chat_id, attempt_id) REFERENCES agent_chats (id, attempt_id) NOT VALID;
CREATE TABLE IF NOT EXISTS predictometer_events (
    id bigserial PRIMARY KEY, attempt_id text NOT NULL REFERENCES agent_workspaces(thread_id) ON DELETE CASCADE,
    event_key text NOT NULL, event jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (attempt_id, event_key)
);
