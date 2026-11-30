"""Require authentication by default; only login-related routes are public."""

import secrets

from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool


# These endpoints authenticate users, verify email, or refresh/revoke a session.
PUBLIC_ROUTES = {
    ('POST', '/auth/signup/start'),
    ('POST', '/auth/signup/verify'),
    ('POST', '/auth/signup/complete'),
    ('POST', '/auth/login'),
    ('POST', '/auth/refresh'),
    ('POST', '/auth/logout'),
    ('GET', '/auth/google/login'),
    ('GET', '/auth/google/callback'),
}


def make_auth_middleware(settings, valid_access, current_user, test_token=None):
    async def authenticate(request, call_next):
        if (request.method, request.url.path) in PUBLIC_ROUTES:
            return await call_next(request)
        if test_token is not None:
            supplied = request.headers.get('authorization', '')
            if not test_token or not secrets.compare_digest(supplied, 'Bearer ' + test_token):
                return JSONResponse({'detail': 'Unauthorized'}, status_code=401)
            return await call_next(request)
        config = settings()
        session = request.cookies.get('mindloom_session')
        if not valid_access(request.cookies.get('mindloom_access'), session, config['jwt_secret']):
            return JSONResponse({'detail': 'Please sign in.'}, status_code=401)
        try:
            user = await run_in_threadpool(current_user, config['database_url'], session)
        except Exception:
            return JSONResponse({'detail': 'Authentication is temporarily unavailable.'}, status_code=503)
        if not user:
            return JSONResponse({'detail': 'Please sign in.'}, status_code=401)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('origin') != config['frontend']:
            return JSONResponse({'detail': 'Invalid request origin.'}, status_code=403)
        request.state.user = user
        return await call_next(request)
    return authenticate
