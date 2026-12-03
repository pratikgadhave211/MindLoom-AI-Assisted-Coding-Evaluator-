from fastapi import APIRouter, HTTPException

from .google import begin_login, finish_login
from .sessions import create_session, current_user, revoke_session
from .settings import settings
from .password import start_signup, verify_signup, complete_signup, password_login
from .tokens import issue_access, valid_access
from .schemas import EmailInput, OTPInput, PasswordInput, LoginInput

router = APIRouter(prefix='/auth')


def check_origin(request, config):
    if request.headers.get('origin') != config['frontend']:
        raise HTTPException(status_code=403, detail='Invalid request origin.')


def signed_in(response, token, config):
    # The session cookie is the refresh credential; access JWTs last 15 minutes.
    response.set_cookie('mindloom_session', token, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=259200)
    response.set_cookie('mindloom_access', issue_access(token, config['jwt_secret']), httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=900)
    return response


from . import email_routes, google_routes, session_routes

router.include_router(email_routes.router)
router.include_router(google_routes.router)
router.include_router(session_routes.router)
