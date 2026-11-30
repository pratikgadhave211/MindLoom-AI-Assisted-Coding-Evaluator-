"""Short-lived access JWTs bound to an existing server-side session."""

from datetime import datetime, timedelta, timezone
import hmac
import jwt

from .sessions import digest


def issue_access(session_token, secret):
    if not secret:
        raise ValueError('JWT signing is not configured.')
    expires = datetime.now(timezone.utc) + timedelta(minutes=15)
    return jwt.encode({'sid': digest(session_token), 'exp': expires, 'type': 'access'}, secret, algorithm='HS256')


def valid_access(access_token, session_token, secret):
    if not access_token or not session_token or not secret:
        return False
    try:
        claims = jwt.decode(access_token, secret, algorithms=['HS256'], options={'require': ['exp', 'sid', 'type']})
        return claims['type'] == 'access' and hmac.compare_digest(claims['sid'], digest(session_token))
    except (jwt.PyJWTError, TypeError, ValueError):
        return False
