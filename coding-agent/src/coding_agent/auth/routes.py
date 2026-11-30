import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel

from .google import begin_login, finish_login
from .sessions import create_session, current_user, revoke_session
from .settings import settings
from .password import start_signup, verify_signup, complete_signup, password_login
from .tokens import issue_access, valid_access

router = APIRouter(prefix='/auth')


class EmailInput(BaseModel):
    email: str


class OTPInput(BaseModel):
    request_id: str
    otp: str


class PasswordInput(BaseModel):
    password: str
    confirm_password: str


class LoginInput(BaseModel):
    email: str
    password: str


def check_origin(request, config):
    if request.headers.get('origin') != config['frontend']:
        raise HTTPException(status_code=403, detail='Invalid request origin.')


def signed_in(response, token, config):
    # The session cookie is the refresh credential; access JWTs last 15 minutes.
    response.set_cookie('mindloom_session', token, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=259200)
    response.set_cookie('mindloom_access', issue_access(token, config['jwt_secret']), httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=900)
    return response


@router.post('/signup/start')
def signup_start(request: Request, data: EmailInput):
    config = settings()
    check_origin(request, config)
    try:
        request_id = start_signup(config, data.email, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=503, detail='Could not send the verification email.') from None
    return {'request_id': request_id, 'message': 'Verification code sent.'}


@router.post('/signup/verify')
def signup_verify(request: Request, data: OTPInput):
    config = settings()
    check_origin(request, config)
    try:
        verification = verify_signup(config, data.request_id, data.otp, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=429, detail=str(error)) from None
    if not verification:
        raise HTTPException(status_code=400, detail='Incorrect or expired code.')
    response = JSONResponse({'message': 'Email verified.'})
    response.set_cookie('mindloom_signup', verification, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=600)
    return response


@router.post('/signup/complete')
def signup_complete(request: Request, data: PasswordInput):
    config = settings()
    check_origin(request, config)
    if data.password != data.confirm_password:
        raise HTTPException(status_code=400, detail='Passwords do not match.')
    try:
        token = complete_signup(config, request.cookies.get('mindloom_signup'), data.password)
        response = signed_in(JSONResponse({'message': 'Account created.'}), token, config)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    response.delete_cookie('mindloom_signup')
    return response


@router.post('/login')
def email_login(request: Request, data: LoginInput):
    config = settings()
    check_origin(request, config)
    try:
        token = password_login(config, data.email, data.password, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    if not token:
        raise HTTPException(status_code=401, detail='Invalid email or password.')
    return signed_in(JSONResponse({'message': 'Signed in.'}), token, config)


@router.post('/refresh')
def refresh(request: Request):
    config = settings()
    check_origin(request, config)
    token = request.cookies.get('mindloom_session')
    if not current_user(config['database_url'], token):
        raise HTTPException(status_code=401, detail='Please sign in.')
    response = JSONResponse({'message': 'Session refreshed.'})
    response.set_cookie('mindloom_access', issue_access(token, config['jwt_secret']), httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=900)
    return response


@router.get('/google/login')
def login():
    config = settings()
    try:
        state, url = begin_login(config)
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    response = RedirectResponse(url)
    response.set_cookie('mindloom_login', state, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=600)
    return response


@router.get('/google/callback')
def callback(request: Request, state: str = '', code: str = ''):
    config = settings()
    cookie = request.cookies.get('mindloom_login', '')
    if not state or not code or not cookie or not secrets.compare_digest(state, cookie):
        raise HTTPException(status_code=400, detail='Login could not be verified. Please try again.')
    try:
        identity = finish_login(config, state, code)
        token = create_session(config['database_url'], identity)
    except Exception:
        raise HTTPException(status_code=400, detail='Google sign-in failed. Please try again.') from None
    response = RedirectResponse(config['frontend'] + '/app', status_code=303)
    response.delete_cookie('mindloom_login')
    return signed_in(response, token, config)


@router.get('/me')
def me(request: Request):
    config = settings()
    token = request.cookies.get('mindloom_session')
    if not valid_access(request.cookies.get('mindloom_access'), token, config['jwt_secret']):
        raise HTTPException(status_code=401, detail='Please sign in.')
    user = current_user(config['database_url'], token)
    if not user:
        raise HTTPException(status_code=401, detail='Please sign in.')
    return user


@router.post('/logout')
def logout(request: Request):
    config = settings()
    if request.headers.get('origin') != config['frontend']:
        raise HTTPException(status_code=403, detail='Invalid request origin.')
    token = request.cookies.get('mindloom_session')
    if not current_user(config['database_url'], token):
        raise HTTPException(status_code=401, detail='Please sign in.')
    revoke_session(config['database_url'], token)
    response = RedirectResponse(config['frontend'], status_code=303)
    response.delete_cookie('mindloom_session')
    response.delete_cookie('mindloom_access')
    return response
