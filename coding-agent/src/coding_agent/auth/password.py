"""Email verification and password login for MindLoom accounts."""

import hashlib
import hmac
import re
import secrets
import smtplib
from email.message import EmailMessage
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from ..database.connection import connect
from .sessions import digest

passwords = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def normalize_email(email):
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Enter a valid email address.')
    return email


def otp_digest(config, request_id, otp):
    if not config.get('otp_secret'):
        raise RuntimeError('Email verification is not configured.')
    return hmac.new(config['otp_secret'].encode(), f'{request_id}:{otp}'.encode(), hashlib.sha256).hexdigest()


def check_rate(db, key, limit):
    # The database lock keeps the limit consistent across API workers.
    db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (key,))
    count = db.execute("SELECT count(*) AS total FROM auth_rate_events WHERE key = %s AND created_at > now() - interval '10 minutes'", (key,)).fetchone()['total']
    if count >= limit:
        raise ValueError('Too many attempts. Please try again later.')
    db.execute('INSERT INTO auth_rate_events (key) VALUES (%s)', (key,))


def send_otp(config, email, otp):
    if not all(config.get(key) for key in ('smtp_host', 'smtp_username', 'smtp_password', 'smtp_from')):
        raise RuntimeError('Email delivery is not configured.')
    message = EmailMessage()
    message['From'] = config['smtp_from']
    message['To'] = email
    message['Subject'] = 'Your MindLoom verification code'
    message.set_content(f'Your MindLoom verification code is {otp}. It expires in 10 minutes.')
    with smtplib.SMTP_SSL(config['smtp_host'], config['smtp_port'], timeout=15) as smtp:
        smtp.login(config['smtp_username'], config['smtp_password'])
        smtp.send_message(message)


def start_signup(config, email, ip):
    email = normalize_email(email)
    request_id, otp = str(uuid4()), f'{secrets.randbelow(1000000):06d}'
    with connect(config['database_url']) as db, db.transaction():
        check_rate(db, 'signup-ip:' + ip, 10)
        check_rate(db, 'signup-email:' + email, 3)
        if db.execute('SELECT 1 FROM users WHERE lower(email) = %s', (email,)).fetchone():
            raise ValueError('An account already exists. Please log in.')
        db.execute("DELETE FROM signup_requests WHERE lower(email) = %s", (email,))
        db.execute("INSERT INTO signup_requests (id, email, otp_hash, expires_at) VALUES (%s, %s, %s, now() + interval '10 minutes')",
                   (request_id, email, otp_digest(config, request_id, otp)))
    try:
        send_otp(config, email, otp)
    except Exception:
        with connect(config['database_url']) as db:
            db.execute('DELETE FROM signup_requests WHERE id = %s', (request_id,))
        raise RuntimeError('Could not send the verification email.') from None
    return request_id


def verify_signup(config, request_id, otp, ip):
    if not isinstance(otp, str) or not re.fullmatch(r'[0-9]{6}', otp):
        return None
    verification = secrets.token_urlsafe(32)
    with connect(config['database_url']) as db, db.transaction():
        check_rate(db, 'verify-ip:' + ip, 30)
        row = db.execute('SELECT otp_hash FROM signup_requests WHERE id = %s AND expires_at > now() AND attempts < 5 AND verified_at IS NULL FOR UPDATE', (request_id,)).fetchone()
        if not row:
            return None
        db.execute('UPDATE signup_requests SET attempts = attempts + 1 WHERE id = %s', (request_id,))
        if not hmac.compare_digest(row['otp_hash'], otp_digest(config, request_id, otp)):
            return None
        db.execute("UPDATE signup_requests SET verification_hash = %s, verified_at = now(), expires_at = now() + interval '10 minutes' WHERE id = %s", (digest(verification), request_id))
    return verification


def validate_password(password):
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise ValueError('Password must contain between 12 and 256 characters.')


def complete_signup(config, verification, password):
    validate_password(password)
    if not verification:
        raise ValueError('Verify your email first.')
    password_hash = passwords.hash(password)
    token = secrets.token_urlsafe(32)
    with connect(config['database_url']) as db, db.transaction():
        row = db.execute('SELECT id, email FROM signup_requests WHERE verification_hash = %s AND verified_at IS NOT NULL AND expires_at > now() FOR UPDATE', (digest(verification),)).fetchone()
        if not row:
            raise ValueError('Verification expired. Please sign up again.')
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', ('account:' + row['email'],))
        if db.execute('SELECT 1 FROM users WHERE lower(email) = %s', (row['email'],)).fetchone():
            raise ValueError('An account already exists. Please log in.')
        user = uuid4()
        db.execute('INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s)', (user, row['email'], password_hash))
        db.execute("INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '3 days')", (digest(token), user))
        db.execute('DELETE FROM signup_requests WHERE id = %s', (row['id'],))
    return token


def password_login(config, email, password, ip):
    email = normalize_email(email)
    with connect(config['database_url']) as db, db.transaction():
        check_rate(db, 'login-ip:' + ip, 30)
        check_rate(db, 'login-email:' + email, 10)
        row = db.execute('SELECT id, password_hash FROM users WHERE lower(email) = %s', (email,)).fetchone()
        try:
            valid = row and row['password_hash'] and passwords.verify(row['password_hash'], password)
        except (VerifyMismatchError, InvalidHashError, TypeError):
            valid = False
        if not valid:
            return None
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '3 days')", (digest(token), row['id']))
    return token
