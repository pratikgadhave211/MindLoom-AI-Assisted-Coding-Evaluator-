-- Google identities remain unique, but an email/password account has no Google ID.
ALTER TABLE users ALTER COLUMN google_subject DROP NOT NULL;
ALTER TABLE users ADD COLUMN password_hash text;
CREATE UNIQUE INDEX users_email_lower_idx ON users (lower(email));

CREATE TABLE signup_requests (
    id text PRIMARY KEY,
    email text NOT NULL,
    otp_hash text NOT NULL,
    verification_hash text,
    attempts integer NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL,
    verified_at timestamptz
);
CREATE INDEX signup_requests_email_idx ON signup_requests (lower(email));

CREATE TABLE auth_rate_events (
    key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auth_rate_events_key_time_idx ON auth_rate_events (key, created_at);
