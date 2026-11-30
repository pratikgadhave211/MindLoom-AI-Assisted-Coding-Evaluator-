import hashlib
import secrets
from uuid import uuid4

from ..database.connection import connect


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def create_session(database_url, identity):
    token = secrets.token_urlsafe(32)
    with connect(database_url) as db, db.transaction():
        user = db.execute('''INSERT INTO users (id, google_subject, email, display_name, picture_url)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT (google_subject) DO UPDATE SET
            email = EXCLUDED.email, display_name = EXCLUDED.display_name,
            picture_url = EXCLUDED.picture_url, updated_at = now() RETURNING id''',
            (uuid4(), identity['sub'], identity['email'], identity.get('name'), identity.get('picture'))).fetchone()
        db.execute("INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '3 days')",
                   (digest(token), user['id']))
    return token


def current_user(database_url, token):
    if not token:
        return None
    with connect(database_url) as db:
        return db.execute('''SELECT u.id, u.email, u.display_name, u.picture_url FROM auth_sessions s
            JOIN users u ON u.id = s.user_id WHERE s.token_hash = %s AND s.expires_at > now()''',
            (digest(token),)).fetchone()


def revoke_session(database_url, token):
    if token:
        with connect(database_url) as db:
            db.execute('DELETE FROM auth_sessions WHERE token_hash = %s', (digest(token),))


def owns_attempt(database_url, user_id, attempt_id):
    with connect(database_url) as db:
        return bool(db.execute('SELECT 1 FROM agent_workspaces WHERE thread_id = %s AND user_id = %s',
                               (attempt_id, user_id)).fetchone())
