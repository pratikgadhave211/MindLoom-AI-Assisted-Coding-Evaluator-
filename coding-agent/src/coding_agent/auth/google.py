import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.id_token import verify_oauth2_token

from ..database.connection import connect
from .sessions import digest


def begin_login(config):
    if not config['client_id'] or not config['client_secret'] or not config['database_url']:
        raise ValueError('Google sign-in is not configured.')
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    with connect(config['database_url']) as db:
        db.execute("INSERT INTO auth_login_states (state_hash, nonce, code_verifier, expires_at) VALUES (%s, %s, %s, now() + interval '10 minutes')",
                   (digest(state), nonce, verifier))
    params = {'client_id': config['client_id'], 'redirect_uri': config['callback'], 'response_type': 'code',
              'scope': 'openid email profile', 'state': state, 'nonce': nonce,
              'code_challenge': challenge, 'code_challenge_method': 'S256'}
    return state, 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params)


def finish_login(config, state, code):
    # Delete first so an authorization response cannot be replayed.
    with connect(config['database_url']) as db:
        saved = db.execute('DELETE FROM auth_login_states WHERE state_hash = %s AND expires_at > now() RETURNING nonce, code_verifier',
                           (digest(state),)).fetchone()
    if not saved:
        raise ValueError('Login expired. Please try again.')
    response = httpx.post('https://oauth2.googleapis.com/token', data={
        'code': code, 'client_id': config['client_id'], 'client_secret': config['client_secret'],
        'redirect_uri': config['callback'], 'grant_type': 'authorization_code',
        'code_verifier': saved['code_verifier'],
    }, timeout=15)
    response.raise_for_status()
    identity = verify_oauth2_token(response.json()['id_token'], GoogleRequest(), config['client_id'])
    if identity.get('nonce') != saved['nonce'] or not identity.get('sub') or not identity.get('email') or not identity.get('email_verified'):
        raise ValueError('Google identity could not be verified.')
    return identity
